// Fork feature (site logo, arakasi1/sm-elite#156): the site's own logo, left of the on-air dot and the site name on
// every theme. A site without one has no image in its header at all. Admins upload, replace and remove it under
// Settings > Theme. Uses $, api, BASE and state from app.js and themeStatus from theme.js.

const SITE_LOGO_MAX = 1024 * 1024;
const SITE_LOGO_ALLOWED = "use a PNG, JPEG or WebP image of at most 1 MB";

function siteLogoImage(version, className, alt) {
  const image = document.createElement("img");
  image.className = className;
  image.alt = alt;
  image.addEventListener("error", () => image.remove());
  image.src = `${BASE}/site/logo?v=${encodeURIComponent(version)}`;
  return image;
}

function renderSiteLogo() {
  const version = state.boot?.site_logo;
  const brand = document.querySelector(".brand");
  brand.querySelector(".site-logo")?.remove();
  // No alt text: the site's name is right beside it.
  if (version) {
    const logo = siteLogoImage(version, "site-logo", "");
    // The header's layout (css/site-logo.css) needs the logo's shape, which only the loaded image tells.
    logo.addEventListener("load", () => logo.style.setProperty("--logo-ratio", logo.naturalWidth / logo.naturalHeight));
    brand.prepend(logo);
  }
  $("site-logo-now").replaceChildren(...(version ? [siteLogoImage(version, "site-logo-preview", "The site logo")] : []));
  $("site-logo-upload").textContent = version ? "Replace the logo" : "Upload a logo";
  $("site-logo-remove").hidden = !version;
}

async function changeSiteLogo(options, done) {
  try {
    state.boot.site_logo = (await api("/api/site/logo", options)).site_logo;
    renderSiteLogo();
    themeStatus(done);
  } catch (error) {
    themeStatus(error.message, true);
  }
}

async function uploadSiteLogo(file) {
  // The server checks again. Asked here first, since a browser still sending a large file may show a refusal as a
  // lost connection, and only a browser can tell that a damaged image won't show.
  if (file.size > SITE_LOGO_MAX) {
    themeStatus(`That file is too large: ${SITE_LOGO_ALLOWED}.`, true);
    return;
  }
  try {
    (await createImageBitmap(file)).close();
  } catch {
    themeStatus(`That file can't be the site logo: ${SITE_LOGO_ALLOWED}.`, true);
    return;
  }
  const body = new FormData();
  body.append("file", file);
  await changeSiteLogo({ method: "POST", body }, state.boot.site_logo ? "Replaced the site logo." : "Uploaded the site logo. Everyone sees it on their next page load.");
}

// A header menu hangs from its button's right edge (app.css). With a logo the buttons can sit at the page's left edge,
// on a row of their own, where a menu would run off the screen: move it right by as much as is cut off.
function keepMenuOnScreen(menu) {
  const panel = menu.querySelector(".menu-panel");
  panel.style.right = "";
  if (!menu.open || !document.querySelector(".brand > .site-logo")) return;
  const cut = 8 - panel.getBoundingClientRect().left;
  if (cut > 0) panel.style.right = `${-cut}px`;
}

function wireSiteLogo() {
  renderSiteLogo();
  for (const menu of document.querySelectorAll(".top-actions > .menu")) {
    menu.addEventListener("toggle", () => keepMenuOnScreen(menu));
  }
  $("site-logo-upload").addEventListener("click", () => $("site-logo-file").click());
  $("site-logo-file").addEventListener("change", (event) => {
    const [file] = event.target.files;
    event.target.value = "";
    if (file) uploadSiteLogo(file);
  });
  $("site-logo-remove").addEventListener("click", () => {
    if (confirm("Remove the site logo? The header goes back to the site name alone, for everyone.")) {
      changeSiteLogo({ method: "DELETE" }, "Removed the site logo.");
    }
  });
}
