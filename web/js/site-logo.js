// Fork feature (site logo, arakasi1/sm-elite#156): the site's own logo, left of the on-air dot and the site name on
// every theme. A site without one has no image in its header at all. Admins upload, replace and remove it in
// js/admin-site.js. Uses BASE and state from app.js.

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
}
