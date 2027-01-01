// The Web SDR dock (#397): a live waterfall along the bottom of the live dashboard, with the band's name and range, a scale
// and the site's repeaters at their frequencies. Hidden, it is a small tab at the bottom left. Each browser remembers
// whether it is hidden and whether it is the taller one; where nobody has chosen, it starts hidden for people whose system
// asks for less motion.
//
// It is connected only while it is open: hiding it lets go at once. When the connection ends, the last picture stays until
// it is hidden and shown again. It doesn't connect again by itself.
//
// app.js calls wireWebSdr on the live dashboard, never on a full page or the map-only page, where the server gave this
// person a Web SDR. Uses app.js's state and js/network.js's labelBesideFrequency only when called.

const WEB_SDR_KEY = "asl-rm-web-sdr-dock";
const WEB_SDR_PHONE = "(max-width: 640px), (max-height: 480px)"; // a phone gets no dock
const WEB_SDR_GAP = 4; // pixels between two repeaters' names

// hidden, tall: what this browser chose. dock, tab: the two elements, of which one shows at most. placed: the site's nodes
// with a frequency (webSdrPlaced). band: what is drawn, which outlives the connection.
const webSdr = { hidden: false, tall: false, dock: null, tab: null, picture: null, placed: [], link: null, band: null, phone: null };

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
  webSdr.placed = webSdrPlaced((state.boot.nodes || []).map(({ id, label, frequency }) => ({ name: labelBesideFrequency(id) || label || id, frequency })));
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
  const taller = webSdrButton("", () => webSdrChoose({ tall: !webSdr.tall }));
  taller.classList.add("web-sdr-taller");
  const hide = webSdrButton("Hide", () => {
    webSdrChoose({ hidden: true });
    webSdr.tab.focus();
  });
  hide.classList.add("web-sdr-hide");
  dock.append(
    webSdrEl("div", "web-sdr-head", webSdrEl("h2"), webSdrEl("span", "web-sdr-band"), webSdrEl("span", "web-sdr-absent"),
      webSdrEl("span", "web-sdr-buttons", taller, hide)),
    webSdrEl("div", "web-sdr-scale"),
    webSdrEl("div", "web-sdr-fall", canvas),
  );
  const tab = webSdrButton("▴ Web SDR", () => {
    webSdrChoose({ hidden: false });
    hide.focus();
  });
  tab.classList.add("web-sdr-tab");
  Object.assign(webSdr, { dock, tab });
  document.body.append(dock, tab);
  webSdr.picture = webSdrPicture(canvas);
  webSdrPaintHead();
  // The width decides where the names go, and the height how much room the page leaves below itself.
  const sizes = new ResizeObserver(webSdrFit);
  sizes.observe(dock);
  sizes.observe(tab);
}

function webSdrChoose(choice) {
  Object.assign(webSdr, choice);
  try {
    localStorage.setItem(WEB_SDR_KEY, JSON.stringify({ hidden: webSdr.hidden, tall: webSdr.tall }));
  } catch {
    // Storage is off or full: the choice holds for this visit.
  }
  webSdrArrange();
}

// Shows the dock, its tab or, on a phone, neither, and is connected only for the dock.
function webSdrArrange() {
  const { dock, tab, hidden, tall, phone } = webSdr;
  const shows = phone.matches ? "" : hidden ? "tab" : "dock";
  dock.hidden = shows !== "dock";
  tab.hidden = shows !== "tab";
  dock.classList.toggle("tall", tall);
  dock.querySelector(".web-sdr-taller").textContent = tall ? "Shorter" : "Taller";
  if (shows) document.documentElement.dataset.webSdr = shows; // css/web-sdr.css leaves room on the page by it
  else delete document.documentElement.dataset.webSdr;
  webSdrFit();
  if (shows === "dock") webSdrWatch();
  else webSdrLeave();
}

function webSdrWatch() {
  if (webSdr.link) return;
  webSdr.picture.clear();
  const link = webSdrConnect(webSdrAddress(state.boot.web_sdr.url, location.href), {
    band: (band) => band && webSdrShowBand(band),
    line: (levels) => webSdr.picture.add(levels, link.settings),
    closed: () => {}, // the link stays, ended, so that only hiding and showing the dock connects again
  });
  webSdr.link = link;
}

function webSdrLeave() {
  webSdr.link?.close();
  webSdr.link = null;
}

// While a band changes the last one stays, since the next is known a moment later.
function webSdrShowBand(band) {
  // Signals of another band would be at the wrong frequencies.
  if (webSdr.band?.low !== band.low || webSdr.band.high !== band.high) webSdr.picture.clear();
  webSdr.band = band;
  webSdrPaintHead();
  webSdrPaintScale();
}

// What the Web SDR says of itself is anyone's text, so it only ever goes in as text.
function webSdrPaintHead() {
  const { dock, band, placed, link } = webSdr;
  const name = state.boot.web_sdr.name || String(link?.details.receiver_name ?? "").trim() || "Web SDR";
  const heading = dock.querySelector("h2");
  heading.textContent = heading.title = name;
  if (!band) return;
  const range = webSdrRange(band);
  dock.querySelector(".web-sdr-band").replaceChildren(webSdrEl("b", "", band.name), " ", range);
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
  const room = dock.hidden ? tab.offsetHeight : dock.offsetHeight;
  document.documentElement.style.setProperty("--web-sdr-room", `${room}px`);
  heardRoom(); // js/heard-panel.js: the page is as much longer, or shorter
  if (dock.hidden) return;
  picture.fit();
  webSdrPaintScale();
}
