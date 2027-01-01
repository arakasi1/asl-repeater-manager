// The Web SDR dock (#397): a live waterfall along the bottom of the live dashboard, with the band's name and range, a scale
// and the site's repeaters at their frequencies, with its bookmarks in a quieter row below them (#402). Hidden, it is a small
// tab at the bottom left. Each browser remembers whether it is hidden and whether it is the taller one; where nobody has
// chosen, it starts hidden for people whose system asks for less motion.
//
// It is connected only while it is open: hiding it lets go at once. Otherwise js/web-sdr-when.js decides when it connects.
// While there is nothing to show (#398), the last picture stays, dimmed, with the reason over it and Try now. Once the login
// has ended where it takes one to have the Web SDR, js/expiry.js has all of it taken away (webSdrEnd).
//
// A click on a repeater or on the waterfall listens (#400): js/web-sdr-listen.js decides what is heard, js/web-sdr-tuner.js has
// the waterfall's part, js/web-sdr-controls.js what plays and its controls, and js/web-sdr-marks.js the repeaters and bookmarks.
// Anything else on the page that wants quiet calls webSdrStop, which does what Stop does.
//
// A phone gets a page of its own in place of the dock (#405, js/web-sdr-phone.js). It is another view of the same connection,
// sound and words, so what both show is made once and painted in whichever of the two there is (webSdr.view).
//
// app.js calls wireWebSdr on the live dashboard, never on a full page or the map-only page, where the server gave this
// person a Web SDR. Uses app.js's state and loggedIn and the other js/web-sdr-*.js scripts only when called.

const WEB_SDR_KEY = "asl-rm-web-sdr-dock";
const WEB_SDR_PHONE = "(max-width: 640px), (max-height: 480px)"; // a phone gets no dock
const WEB_SDR_VOLUME = 0.7; // where nobody has chosen

// hidden, tall, radio, volume: what this browser chose. dock, tab: the two elements, of which one shows at most. phone: whether the
// window is a phone's (a MediaQueryList). shows: "dock", "tab", "page" on a phone that has it open, or "" on one that hasn't.
// view: what is painted, which is the dock (docked) but while a phone's page is open:
//   box       its element
//   picture   its waterfall (webSdrPicture), and tuner, what one points at there (webSdrTuner)
//   names     paints the names of what is in the band
//   hint      what it says while nothing plays
//   home      where the keyboard goes when what it was on is gone: a selector
// placed: the site's nodes with a frequency (webSdrPlaced). bookmarks: the site's, less any on a repeater's channel; playable: those
// in a mode that can be played, as far as is known. when: the connection, over all its tries (webSdrWhen). band, name: what is
// drawn and what the Web SDR calls itself, which both outlive a connection. listen, player: what is heard (webSdrListen) and the
// browser's sound (webSdrPlayer). frame, meter: the browser's, asked for to paint in, all of it and the squelch's bar alone. ahead:
// how far the dashboard's clock is ahead of this browser's, in ms, by what its replies say (app.js's api, webSdrAhead).
const webSdr = { hidden: false, tall: false, radio: "", volume: WEB_SDR_VOLUME, dock: null, tab: null, phone: null, shows: null, view: null, docked: null, placed: [], bookmarks: [], playable: [], when: null, listen: null, player: null, band: null, name: "", frame: 0, meter: 0, ahead: 0 };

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
  if (saved.volume > 0 && saved.volume <= 1) webSdr.volume = Number(saved.volume);
  webSdr.placed = webSdrRepeaters();
  webSdr.bookmarks = webSdr.playable = (state.boot.web_sdr.bookmarks ?? []).filter(({ frequency }) => !webSdrOnRepeater(frequency, webSdr.placed));
  webSdr.when = webSdrWhen((on) => webSdrConnect(webSdrAddress(state.boot.web_sdr.url, location.href), on), {
    state: () => {
      // Lines from after a gap would look as if they followed the last ones.
      if (["off", "watching"].includes(webSdr.when.state)) webSdr.view.picture.clear();
      webSdrPaint();
    },
    band: (band) => {
      webSdr.listen.band(band);
      if (band) webSdrShowBand(band);
    },
    line: (levels) => {
      webSdr.view.picture.add(levels, webSdr.when.link.settings);
      webSdr.listen.line(levels);
    },
    sound: (data) => webSdr.listen.sound(data),
    meter: (level) => {
      webSdr.listen.meter(level);
      webSdr.meter ||= requestAnimationFrame(webSdrPaintMeter);
    },
    metadata: (value) => webSdr.listen.metadata(value),
    gone: () => webSdr.listen.gone(),
    radios: () => {
      webSdr.listen.radios();
      webSdrPaint();
    },
    modes: webSdrPaint,
  }, { visible: !document.hidden, radio: webSdr.radio, listening: () => webSdr.listen.active, time: () => Date.now() + webSdr.ahead });
  webSdr.player = webSdrPlayer(() => webSdr.listen.browser());
  webSdr.listen = webSdrListen(webSdr.when, webSdr.player, webSdrPaint, { volume: webSdr.volume });
  document.addEventListener("visibilitychange", () => {
    webSdr.when.see(!document.hidden);
    if (!document.hidden) webSdr.listen.back();
  });
  window.addEventListener("focus", () => webSdr.listen.back());
  // Anywhere on the page, also where a click or a key is kept from going further.
  for (const use of ["pointermove", "pointerdown", "wheel", "keydown"]) document.addEventListener(use, webSdr.when.touch, { capture: true, passive: true });
  webSdrBuild();
  webSdr.phone = matchMedia(WEB_SDR_PHONE);
  webSdr.phone.addEventListener("change", webSdrArrange);
  webSdrPhoneWire();
  webSdrArrange();
}

function webSdrBuild() {
  const dock = webSdrEl("section", "web-sdr");
  dock.setAttribute("aria-label", "Web SDR");
  const taller = webSdrButton("", () => webSdrChoose({ tall: !webSdr.tall }));
  taller.classList.add("web-sdr-taller");
  const hide = webSdrButton("Hide", () => {
    webSdrChoose({ hidden: true });
    webSdr.tab.focus();
  });
  hide.classList.add("web-sdr-hide");
  const { fall, ...waterfall } = webSdrFall();
  const [pick, moved] = webSdrRadioPart();
  dock.append(
    webSdrEl("div", "web-sdr-head", webSdrEl("div", "web-sdr-which", webSdrEl("h2"), webSdrEl("span", "web-sdr-band")), pick,
      webSdrSoundPart([moved, webSdrEl("span", "web-sdr-absent")], webSdrVolume()),
      webSdrEl("span", "web-sdr-buttons", ...webSdrOwnPage(), taller, hide)),
    webSdrEl("div", "web-sdr-scale"),
    fall,
  );
  fall.append(webSdrSay()); // over it, and its clicks go through to it
  const tab = webSdrButton("▴ Web SDR", () => {
    webSdrChoose({ hidden: false });
    hide.focus();
  });
  tab.classList.add("web-sdr-tab");
  const docked = { box: dock, ...waterfall, names: webSdrPaintScale, hint: "Click a repeater or the waterfall to listen", home: ".web-sdr-taller" };
  Object.assign(webSdr, { dock, tab, docked, view: docked });
  document.body.append(dock, tab);
  // The width decides where the names go, and the height how much room the page leaves below itself.
  const sizes = new ResizeObserver(webSdrFit);
  sizes.observe(dock);
  sizes.observe(fall); // it gives way when the line above it needs more room, and the dock stays as it is
  sizes.observe(tab);
}

// The waterfall, which runs across or `down`: its box, the picture in it and what one can click on there.
function webSdrFall(down = false) {
  const canvas = webSdrEl("canvas");
  canvas.setAttribute("role", "img");
  canvas.setAttribute("aria-label", "Waterfall");
  const fall = webSdrEl("div", "web-sdr-fall", canvas);
  const tuner = webSdrTuner(fall, {
    band: () => webSdr.band,
    places: () => [...webSdr.placed, ...webSdr.playable],
    tuned: () => webSdr.listen.tuned?.frequency ?? null,
    named: webSdrNamed,
    tune: (frequency) => webSdr.listen.tune(frequency, webSdrModeAt(frequency)),
  }, down);
  return { fall, picture: webSdrPicture(canvas, down), tuner };
}

// The switch between radios, and the words for one that stopped working or never came.
function webSdrRadioPart() {
  const pick = webSdrEl("select", "web-sdr-radio");
  pick.setAttribute("aria-label", "Radio");
  pick.addEventListener("change", () => {
    webSdr.listen.stop();
    webSdr.when.radio.pick(pick.value);
    webSdrChoose({ radio: pick.value });
    webSdrPaintRadios();
  });
  const moved = webSdrEl("span", "web-sdr-moved");
  moved.setAttribute("role", "status");
  return [pick, moved];
}

// Why there is no picture, and what to do about it.
function webSdrSay() {
  const words = webSdrEl("span");
  words.setAttribute("role", "status");
  const left = webSdrEl("b", "web-sdr-left"); // by itself, or a screen reader would say every second of it
  return webSdrEl("div", "web-sdr-say", words, left, webSdrButton("Try now", () => webSdr.when.tryNow()), ...webSdrSetupLink());
}

// For whatever else on the page wants quiet: ends the Web SDR's sound as its Stop does. The waterfall and the frequency stay,
// and Listen brings it back. There may be no Web SDR, or nothing that plays.
function webSdrStop() {
  webSdr.listen?.stop();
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
  webSdrRemember(choice);
  webSdrArrange();
}

function webSdrRemember(choice) {
  Object.assign(webSdr, choice);
  try {
    const { hidden, tall, radio, volume } = webSdr;
    localStorage.setItem(WEB_SDR_KEY, JSON.stringify({ hidden, tall, ...(radio && { radio }), ...(volume !== WEB_SDR_VOLUME && { volume }) }));
  } catch {
    // Storage is off or full: the choice holds for this visit.
  }
}

// Shows the dock or its tab, or on a phone the link to its page or that page, and is connected only for the dock and the page.
// From one to another everything ends. A phone that is turned has the same page before and after.
function webSdrArrange() {
  if (!webSdr.dock) return; // webSdrEnd
  const { dock, tab, hidden, tall, phone } = webSdr;
  if (!phone.matches && webSdrPhoneAsked()) webSdrPhoneLeave();
  const shows = phone.matches ? (webSdrPhoneAsked() ? "page" : "") : hidden ? "tab" : "dock";
  if (shows !== webSdr.shows) {
    webSdr.when.stop();
    webSdr.shows = shows;
    webSdrPhoneArrange();
  }
  dock.hidden = shows !== "dock";
  tab.hidden = shows !== "tab";
  dock.classList.toggle("tall", tall);
  dock.querySelector(".web-sdr-taller").textContent = tall ? "Shorter" : "Taller";
  if (["dock", "tab"].includes(shows)) document.documentElement.dataset.webSdr = shows; // css/web-sdr.css leaves room on the page by it
  else delete document.documentElement.dataset.webSdr;
  webSdrFit();
  if (["dock", "page"].includes(shows)) webSdr.when.start();
}

// The login has ended, and without one there is no Web SDR here: lets go of it and leaves nothing of it to see. The page
// reloads too, but unsaved work can hold that off for long.
function webSdrEnd() {
  const { dock, tab, when } = webSdr;
  if (!dock) return;
  when.stop();
  webSdr.player.close();
  cancelAnimationFrame(webSdr.frame);
  cancelAnimationFrame(webSdr.meter);
  dock.remove();
  tab.remove();
  webSdrPhoneEnd();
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
    webSdrPaintSound();
    webSdr.view.names();
  });
}

// Whether there is a picture, and if not, why.
function webSdrPaintState() {
  const { view: { box, home }, when } = webSdr;
  const say = box.querySelector(".web-sdr-say");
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
    const focused = setup === document.activeElement;
    setup.hidden = when.state !== "unreachable";
    if (focused && setup.hidden) again.focus();
  }
  if (again.hidden && tried) box.querySelector(home).focus();
  box.querySelector(".web-sdr-fall").classList.toggle("still", Boolean(when.words));
}

// The switch between radios, where there is more than one, and what to say after one stopped working.
function webSdrPaintRadios() {
  const { view: { box }, when: { radio } } = webSdr;
  const pick = box.querySelector(".web-sdr-radio");
  const options = radio.list.map(({ id, name }) => new Option(name, id));
  const same = options.length === pick.length && options.every(({ text, value }, index) => text === pick[index].text && value === pick[index].value);
  if (!same) pick.replaceChildren(...options); // this would close it, if someone has it open
  pick.value = radio.picked;
  pick.hidden = options.length < 2;
  const now = radio.list.find(({ id }) => id === radio.picked)?.name;
  const moved = box.querySelector(".web-sdr-moved");
  const lost = radio.lost ? `${radio.lost} stopped working, so the Web SDR moved you to` : radio.missed && `${radio.missed} isn't available right now, so you are still on`;
  const words = lost && now ? `${lost} ${now}.` : "";
  if (moved.textContent !== words) moved.textContent = moved.title = words;
}

// While a band changes the last one stays, since the next is known a moment later.
function webSdrShowBand(band) {
  // Signals of another band would be at the wrong frequencies.
  if (webSdr.band?.low !== band.low || webSdr.band.high !== band.high) webSdr.view.picture.clear();
  webSdr.band = band;
  webSdrPaint();
}

// What the Web SDR says of itself is anyone's text, so it only ever goes in as text.
function webSdrPaintHead() {
  const { view: { box }, band, placed, when } = webSdr;
  webSdr.name = webSdrText(when.link?.details.receiver_name).trim() || webSdr.name;
  const heading = box.querySelector("h2");
  heading.textContent = heading.title = state.boot.web_sdr.name || webSdr.name || "Web SDR";
  if (!band) return;
  const range = webSdrRange(band);
  box.querySelector(".web-sdr-band").replaceChildren(webSdrEl("b", "", band.name), " ", range);
  box.querySelector(".web-sdr-band b").title = band.name; // where it is cut off
  const gone = placed.filter(({ frequency }) => !webSdrWithin(band, frequency)).flatMap(({ names }) => names);
  const absent = box.querySelector(".web-sdr-absent");
  absent.textContent = absent.title = gone.length ? `Not in this band: ${gone.join(", ")}` : "";
  box.querySelector("canvas").setAttribute("aria-label", `Waterfall of ${[band.name, range].filter(Boolean).join(", ")}`);
}

// After the window, the dock or the phone's page changed size.
function webSdrFit() {
  const { dock, tab, shows } = webSdr;
  if (!dock) return;
  const room = dock.hidden ? tab.offsetHeight : dock.offsetHeight;
  document.documentElement.style.setProperty("--web-sdr-room", `${room}px`);
  heardRoom(); // js/heard-panel.js: the page is as much longer, or shorter
  if (!["dock", "page"].includes(shows)) return;
  webSdr.view.picture.fit();
  webSdr.view.names();
}
