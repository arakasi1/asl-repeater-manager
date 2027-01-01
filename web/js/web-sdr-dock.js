// The Web SDR dock (#397): a live waterfall along the bottom of the live dashboard, with the band's name and range, a scale
// and the site's repeaters at their frequencies. Hidden, it is a small tab at the bottom left. Each browser remembers
// whether it is hidden and whether it is the taller one; where nobody has chosen, it starts hidden for people whose system
// asks for less motion.
//
// It is connected only while it is open: hiding it lets go at once. Otherwise js/web-sdr-when.js decides when it connects.
// While there is nothing to show (#398), the last picture stays, dimmed, with the reason over it and Try now. Once the login
// has ended where it takes one to have the Web SDR, js/expiry.js has all of it taken away (webSdrEnd).
//
// app.js calls wireWebSdr on the live dashboard, never on a full page or the map-only page, where the server gave this
// person a Web SDR. Uses app.js's state and loggedIn, and js/network.js's labelBesideFrequency, only when called.

const WEB_SDR_KEY = "asl-rm-web-sdr-dock";
const WEB_SDR_PHONE = "(max-width: 640px), (max-height: 480px)"; // a phone gets no dock
const WEB_SDR_GAP = 4; // pixels between two repeaters' names

// hidden, tall, radio: what this browser chose. dock, tab: the two elements, of which one shows at most. placed: the site's
// nodes with a frequency (webSdrPlaced). when: the connection, over all its tries (webSdrWhen). band, name: what is drawn and
// what the Web SDR calls itself, which both outlive a connection. frame: the browser's, asked for to paint in. ahead: how far
// the dashboard's clock is ahead of this browser's, in ms, by what its replies say (app.js's api, webSdrAhead).
const webSdr = { hidden: false, tall: false, radio: "", dock: null, tab: null, picture: null, placed: [], when: null, band: null, name: "", frame: 0, phone: null, ahead: 0 };

function webSdrEl(tag, className = "", ...children) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  element.append(...children);
  return element;
}

function webSdrButton(text, act) {
  const button = webSdrEl("button", "ghost", text);
  button.type = "button";
  button.addEventListener("click", act);
  return button;
}

function wireWebSdr() {
  let saved = {};
  try {
    saved = JSON.parse(localStorage.getItem(WEB_SDR_KEY)) ?? {};
  } catch {
    // Storage is off, or holds something else: as if nobody had chosen.
  }
  webSdr.hidden = saved.hidden ?? matchMedia("(prefers-reduced-motion: reduce)").matches;
  webSdr.tall = saved.tall === true;
  webSdr.radio = typeof saved.radio === "string" ? saved.radio : "";
  webSdr.placed = webSdrPlaced((state.boot.nodes || []).map(({ id, label, frequency }) => ({ name: labelBesideFrequency(id) || label || id, frequency })));
  webSdr.when = webSdrWhen((on) => webSdrConnect(webSdrAddress(state.boot.web_sdr.url, location.href), on), {
    state: () => {
      // Lines from after a gap would look as if they followed the last ones.
      if (["off", "watching"].includes(webSdr.when.state)) webSdr.picture.clear();
      webSdrPaint();
    },
    band: (band) => band && webSdrShowBand(band),
    line: (levels) => webSdr.picture.add(levels, webSdr.when.link.settings),
    radios: webSdrPaint,
  }, { visible: !document.hidden, radio: webSdr.radio, time: () => Date.now() + webSdr.ahead });
  document.addEventListener("visibilitychange", () => webSdr.when.see(!document.hidden));
  // Anywhere on the page, also where a click or a key is kept from going further.
  for (const use of ["pointermove", "pointerdown", "wheel", "keydown"]) document.addEventListener(use, webSdr.when.touch, { capture: true, passive: true });
  webSdrBuild();
  webSdr.phone = matchMedia(WEB_SDR_PHONE);
  webSdr.phone.addEventListener("change", webSdrArrange);
  webSdrArrange();
}

function webSdrBuild() {
  const dock = webSdrEl("section", "web-sdr");
  dock.setAttribute("aria-label", "Web SDR");
  const canvas = webSdrEl("canvas");
  canvas.setAttribute("role", "img");
  canvas.setAttribute("aria-label", "Waterfall");
  const pick = webSdrEl("select", "web-sdr-radio");
  pick.setAttribute("aria-label", "Radio");
  pick.addEventListener("change", () => {
    webSdr.when.radio.pick(pick.value);
    webSdrChoose({ radio: pick.value });
    webSdrPaintRadios();
  });
  const moved = webSdrEl("span", "web-sdr-moved");
  moved.setAttribute("role", "status");
  const words = webSdrEl("span");
  words.setAttribute("role", "status");
  const left = webSdrEl("b", "web-sdr-left"); // by itself, or a screen reader would say every second of it
  const say = webSdrEl("div", "web-sdr-say", words, left, webSdrButton("Try now", () => webSdr.when.tryNow()), ...webSdrSetupLink());
  const taller = webSdrButton("", () => webSdrChoose({ tall: !webSdr.tall }));
  taller.classList.add("web-sdr-taller");
  const hide = webSdrButton("Hide", () => {
    webSdrChoose({ hidden: true });
    webSdr.tab.focus();
  });
  hide.classList.add("web-sdr-hide");
  dock.append(
    webSdrEl("div", "web-sdr-head", webSdrEl("h2"), webSdrEl("span", "web-sdr-band"), pick, moved, webSdrEl("span", "web-sdr-absent"),
      webSdrEl("span", "web-sdr-buttons", ...webSdrOwnPage(), taller, hide)),
    webSdrEl("div", "web-sdr-scale"),
    webSdrEl("div", "web-sdr-fall", canvas, say),
  );
  const tab = webSdrButton("▴ Web SDR", () => {
    webSdrChoose({ hidden: false });
    hide.focus();
  });
  tab.classList.add("web-sdr-tab");
  Object.assign(webSdr, { dock, tab });
  document.body.append(dock, tab);
  webSdr.picture = webSdrPicture(canvas);
  // The width decides where the names go, and the height how much room the page leaves below itself.
  const sizes = new ResizeObserver(webSdrFit);
  sizes.observe(dock);
  sizes.observe(canvas.parentElement); // it gives way when the line above it needs more room, and the dock stays as it is
  sizes.observe(tab);
}

// A link to the Web SDR's own page, for people who are logged in.
function webSdrOwnPage() {
  if (!loggedIn()) return [];
  const link = webSdrEl("a", "", "Web SDR's page ↗");
  link.href = new URL(state.boot.web_sdr.url, location.href);
  link.target = "_blank";
  link.rel = "noopener";
  return [link];
}

// To the Admin page's tab with its Check, for admins, who alone are sent the setup.
function webSdrSetupLink() {
  if (!state.boot.web_sdr_setup) return [];
  const link = webSdrEl("a", "", "Check the setup");
  link.href = pageHref("admin", "web-sdr");
  link.hidden = true;
  return [link];
}

function webSdrChoose(choice) {
  Object.assign(webSdr, choice);
  try {
    const { hidden, tall, radio } = webSdr;
    localStorage.setItem(WEB_SDR_KEY, JSON.stringify({ hidden, tall, ...(radio && { radio }) }));
  } catch {
    // Storage is off or full: the choice holds for this visit.
  }
  webSdrArrange();
}

// Shows the dock, its tab or, on a phone, neither, and is connected only for the dock.
function webSdrArrange() {
  if (!webSdr.dock) return; // webSdrEnd
  const { dock, tab, hidden, tall, phone } = webSdr;
  const shows = phone.matches ? "" : hidden ? "tab" : "dock";
  dock.hidden = shows !== "dock";
  tab.hidden = shows !== "tab";
  dock.classList.toggle("tall", tall);
  dock.querySelector(".web-sdr-taller").textContent = tall ? "Shorter" : "Taller";
  if (shows) document.documentElement.dataset.webSdr = shows; // css/web-sdr.css leaves room on the page by it
  else delete document.documentElement.dataset.webSdr;
  webSdrFit();
  if (shows === "dock") webSdr.when.start();
  else webSdr.when.stop();
}

// The login has ended, and without one there is no Web SDR here: lets go of it and leaves nothing of it to see. The page
// reloads too, but unsaved work can hold that off for long.
function webSdrEnd() {
  const { dock, tab, when } = webSdr;
  if (!dock) return;
  when.stop();
  cancelAnimationFrame(webSdr.frame);
  dock.remove();
  tab.remove();
  webSdr.dock = webSdr.tab = null;
  delete state.boot.web_sdr;
  delete document.documentElement.dataset.webSdr;
  document.documentElement.style.removeProperty("--web-sdr-room");
  heardRoom(); // js/heard-panel.js
}

// Shows what the connection has told, in the browser's next frame: however much a Web SDR sends, once is enough.
function webSdrPaint() {
  webSdr.frame ||= requestAnimationFrame(() => {
    webSdr.frame = 0;
    webSdrPaintHead();
    webSdrPaintRadios();
    webSdrPaintState();
    webSdrPaintScale();
  });
}

// Whether there is a picture, and if not, why.
function webSdrPaintState() {
  const { dock, when } = webSdr;
  const say = dock.querySelector(".web-sdr-say");
  const again = say.querySelector("button");
  const tried = say.contains(document.activeElement);
  say.querySelector("span").textContent = when.words;
  const left = say.querySelector(".web-sdr-left");
  left.textContent = `Back in ${when.left} s`;
  left.hidden = !when.left;
  again.textContent = when.state === "paused" ? "Resume" : "Try now";
  // While it connects, the button stays if it was there, so that the keyboard isn't thrown off it.
  if (when.state !== "connecting") again.hidden = !when.words || when.state === "break";
  else if (!tried) again.hidden = true;
  const setup = say.querySelector("a");
  if (setup) {
    const left = setup === document.activeElement;
    setup.hidden = when.state !== "unreachable";
    if (left && setup.hidden) again.focus();
  }
  if (again.hidden && tried) dock.querySelector(".web-sdr-taller").focus();
  dock.querySelector(".web-sdr-fall").classList.toggle("still", Boolean(when.words));
}

// The switch between radios, where there is more than one, and what to say after one stopped working.
function webSdrPaintRadios() {
  const { dock, when: { radio } } = webSdr;
  const pick = dock.querySelector(".web-sdr-radio");
  const options = radio.list.map(({ id, name }) => new Option(name, id));
  const same = options.length === pick.length && options.every(({ text, value }, index) => text === pick[index].text && value === pick[index].value);
  if (!same) pick.replaceChildren(...options); // this would close it, if someone has it open
  pick.value = radio.picked;
  pick.hidden = options.length < 2;
  const now = radio.list.find(({ id }) => id === radio.picked)?.name;
  dock.querySelector(".web-sdr-moved").textContent = radio.lost && now ? `${radio.lost} stopped working, so the Web SDR moved you to ${now}.` : "";
}

// While a band changes the last one stays, since the next is known a moment later.
function webSdrShowBand(band) {
  // Signals of another band would be at the wrong frequencies.
  if (webSdr.band?.low !== band.low || webSdr.band.high !== band.high) webSdr.picture.clear();
  webSdr.band = band;
  webSdrPaint();
}

// What the Web SDR says of itself is anyone's text, so it only ever goes in as text.
function webSdrPaintHead() {
  const { dock, band, placed, when } = webSdr;
  webSdr.name = webSdrText(when.link?.details.receiver_name).trim() || webSdr.name;
  const heading = dock.querySelector("h2");
  heading.textContent = heading.title = state.boot.web_sdr.name || webSdr.name || "Web SDR";
  if (!band) return;
  const range = webSdrRange(band);
  dock.querySelector(".web-sdr-band").replaceChildren(webSdrEl("b", "", band.name), " ", range);
  dock.querySelector(".web-sdr-band b").title = band.name; // where it is cut off
  const gone = placed.filter(({ frequency }) => !webSdrWithin(band, frequency)).flatMap(({ names }) => names);
  dock.querySelector(".web-sdr-absent").textContent = gone.length ? `Not in this band: ${gone.join(", ")}` : "";
  dock.querySelector("canvas").setAttribute("aria-label", `Waterfall of ${[band.name, range].filter(Boolean).join(", ")}`);
}

// The scale's numbers, and above them the repeaters that are in the band, each with a line down to its frequency. Where
// repeaters are close together their names move aside, and the lines slant.
function webSdrPaintScale() {
  const { dock, band, placed } = webSdr;
  const scale = dock.querySelector(".web-sdr-scale");
  const size = scale.clientWidth;
  if (!band || !size) return;
  const at = (frequency) => webSdrPlace(band, frequency) * size;
  const ticks = webSdrTicks(band, size).map(({ frequency, text }) => {
    const tick = webSdrEl("span", "web-sdr-tick", text);
    tick.style.left = `${at(frequency)}px`;
    return tick;
  });
  const here = placed.filter(({ frequency }) => webSdrWithin(band, frequency));
  const marks = here.map(({ frequency, names }) => {
    const channel = webSdrChannel(frequency);
    const mark = webSdrEl("li", "web-sdr-mark", webSdrEl("span", "", names.join(", ")), webSdrEl("small", "", channel));
    mark.title = `${names.join(", ")} ${channel}`;
    return mark;
  });
  const list = webSdrEl("ul", "web-sdr-marks", ...marks);
  list.setAttribute("aria-label", "Repeaters in this band");
  const lines = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  lines.setAttribute("class", "web-sdr-lines");
  lines.setAttribute("aria-hidden", "true");
  scale.replaceChildren(lines, ...ticks, list);
  const wanted = marks.map((mark, index) => ({ at: at(here[index].frequency) - WEB_SDR_GAP, width: Math.ceil(mark.getBoundingClientRect().width) }));
  webSdrSpread(wanted, size - 2 * WEB_SDR_GAP, WEB_SDR_GAP).forEach(({ left, width }, index) => {
    const mark = marks[index];
    mark.classList.toggle("cut", width < wanted[index].width); // its name needs the room more than its frequency
    mark.style.left = `${left + WEB_SDR_GAP}px`;
    mark.style.width = `${width}px`;
    const line = document.createElementNS("http://www.w3.org/2000/svg", "line");
    const to = at(here[index].frequency);
    const from = Math.max(left + 2 * WEB_SDR_GAP, Math.min(left + width, to)); // from where the name is nearest
    const ends = { x1: from, y1: mark.offsetTop + mark.offsetHeight, x2: to, y2: scale.clientHeight };
    for (const [name, value] of Object.entries(ends)) line.setAttribute(name, value);
    lines.append(line);
  });
}

// After the window or the dock changed size.
function webSdrFit() {
  const { dock, tab, picture } = webSdr;
  if (!dock) return;
  const room = dock.hidden ? tab.offsetHeight : dock.offsetHeight;
  document.documentElement.style.setProperty("--web-sdr-room", `${room}px`);
  heardRoom(); // js/heard-panel.js: the page is as much longer, or shorter
  if (dock.hidden) return;
  picture.fit();
  webSdrPaintScale();
}
