// The Admin page's Web SDR tab (#394): the address in use and what was wrong with the setup when the dashboard started.
// It is there whenever asl-rm.ini has anything for the address, right or wrong, so a mistake shows here too. Nothing is
// set here: the address opens the page's security policy, so it stays in the file (ADR 0012).
//
// Check (#403) tries the address from this browser, as a viewer's would: the dashboard's server never connects to it. It
// runs only when pressed. js/web-sdr-check.js decides what it found.
//
// Loaded after js/pages.js, whose addPageTab lists it. Uses app.js's globals (state), js/admin-status.js's sysRows and
// pages.js's and web-sdr-check.js's only when called.

// checks: every check this page makes (webSdrChecks), kept while the tab is closed, since they have to be some time apart.
// stop: ends the one that runs.
const webSdrAdmin = { checks: null, stop: null };

addPageTab("admin", {
  id: "web-sdr",
  label: "Web SDR",
  role: "admin",
  available: () => Boolean(state.boot.web_sdr_setup), // the server sends it to admins only
  build(panel) {
    const { url } = state.boot.web_sdr_setup;
    panel.append(webSdrSetupSection(state.boot.web_sdr_setup));
    if (!url) return; // there is nothing to check, and the problems say why
    webSdrAdmin.checks ??= webSdrChecks(url, location.href, webSdrAnswers);
    panel.append(webSdrCheckSection(url));
  },
  leave() {
    webSdrAdmin.stop?.();
    webSdrAdmin.stop = null;
  },
});

function webSdrSetupSection({ url, problems }) {
  const heading = pageEl("h3", { id: "web-sdr-setup-title", textContent: "Setup" });
  // The demo's made-up one is on the dashboard itself, so its address comes without the dashboard's.
  const section = pageEl("section", { id: "web-sdr-setup", className: "site-section" }, heading,
    pageEl("p", {}, "Address: ", url ? pageEl("code", { textContent: new URL(url, location.href).href }) : "none in use, so the Web SDR is off"));
  section.setAttribute("aria-labelledby", heading.id);
  if (problems.length) {
    section.append(pageEl("h4", { textContent: "Problems" }),
      pageEl("ul", { className: "web-sdr-problems" }, ...problems.map((text) => pageEl("li", { textContent: text }))));
  } else {
    section.append(pageEl("p", { textContent: "No problems found." }));
  }
  section.append(pageEl("p", { className: "hint", textContent: "Set in asl-rm.ini, under [web_sdr], and checked as the dashboard starts. Restart the dashboard after a change." }));
  return section;
}

function webSdrCheckSection(url) {
  const { checks } = webSdrAdmin;
  const heading = pageEl("h3", { id: "web-sdr-check-title", textContent: "Check" });
  const found = pageEl("div", { className: "web-sdr-found" });
  found.setAttribute("role", "status");
  const section = pageEl("section", { id: "web-sdr-check", className: "site-section" }, heading);
  section.setAttribute("aria-labelledby", heading.id);
  if (checks.mixed) { // known already, and a check would find nothing else
    found.append(webSdrFindsLine("mixed"));
    section.append(found);
    return section;
  }
  const button = pageEl("button", { type: "button", textContent: "Check" });
  button.addEventListener("click", () => {
    if (webSdrAdmin.stop) return;
    button.setAttribute("aria-disabled", "true"); // not disabled, which would take the keyboard off it
    found.replaceChildren(pageEl("p", { textContent: "Checking…" }));
    webSdrAdmin.stop = checks.run(({ outcome, link, band }) => {
      webSdrAdmin.stop = null;
      button.removeAttribute("aria-disabled");
      found.replaceChildren(webSdrFindsLine(outcome, link));
      if (outcome !== "works") return;
      found.append(sysRows(webSdrFacts(link, band)));
      if (webSdrPrivate(url, location.href)) found.append(pageEl("p", { textContent: "This is a private address: only people on that network can reach it." }));
    });
  });
  section.append(pageEl("p", { className: "hint", textContent: "Connects to the Web SDR from this browser, as a viewer's does, and disconnects as soon as it knows how that went. It can take up to half a minute." }),
    button, found);
  return section;
}

// An outcome in words, red where the setup is what has to change.
function webSdrFindsLine(outcome, link) {
  return pageEl("p", { className: WEB_SDR_RIGHT.has(outcome) ? "" : "form-error", textContent: webSdrFinds(outcome, link) });
}

// Whether a plain web request to the address gets an answer, for webSdrChecks. The answer is another site's, which the page
// may not read, but that there is one is all it takes. Nothing of this site goes along.
//
// An answer that leads on to another address fails, since the page's policy opens for this one only. But then the browser
// reports the policy, which it doesn't where nothing answered. Some report it just after the request has failed.
function webSdrAnswers(address, said) {
  const over = new AbortController();
  const { signal } = over;
  const { origin } = new URL(address);
  document.addEventListener("securitypolicyviolation", ({ blockedURI }) => blockedURI.startsWith(origin) && said(true), { signal });
  fetch(address, { mode: "no-cors", credentials: "omit", referrerPolicy: "no-referrer", cache: "no-store", signal })
    .then(() => said(true), () => setTimeout(said, 300, false));
  return () => over.abort();
}
