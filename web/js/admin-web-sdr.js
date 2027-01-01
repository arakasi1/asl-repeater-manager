// The Admin page's Web SDR tab (#394): the address in use and what was wrong with the setup when the dashboard started.
// It is there whenever asl-rm.ini has anything for the address, right or wrong, so a mistake shows here too. Nothing is
// set here: the address opens the page's security policy, so it stays in the file (ADR 0012).
//
// Loaded after js/pages.js, whose addPageTab lists it. Uses app.js's globals (state) and pages.js's only when called.

addPageTab("admin", {
  id: "web-sdr",
  label: "Web SDR",
  role: "admin",
  available: () => Boolean(state.boot.web_sdr_setup), // the server sends it to admins only
  build(panel) {
    panel.append(webSdrSetupSection(state.boot.web_sdr_setup));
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
