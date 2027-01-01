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
// the waterfall's part. The squelch sets itself or is set by hand, and a menu has the modes (#401). Anything else on the page
// that wants quiet calls webSdrStop, which does what Stop does. Who talks on a digital frequency stands beside what plays
// (#406), by webSdrCallsPart and webSdrPaintCalls.
//
// A phone gets a page of its own in place of the dock (#405, js/web-sdr-phone.js). It is another view of the same connection,
// sound and words, so what both show is made and painted here, in whichever of the two there is.
//
// app.js calls wireWebSdr on the live dashboard, never on a full page or the map-only page, where the server gave this
// person a Web SDR. Uses app.js's state and loggedIn, js/network.js's labelBesideFrequency and js/web-sdr-phone.js, only when
// called.

const WEB_SDR_KEY = "asl-rm-web-sdr-dock";
const WEB_SDR_PHONE = "(max-width: 640px), (max-height: 480px)"; // a phone gets no dock
const WEB_SDR_GAP = 4; // pixels between two repeaters' names
const WEB_SDR_VOLUME = 0.7; // where nobody has chosen
const WEB_SDR_SQUELCH = { least: -120, most: 0 }; // dB: the slider's ends, from below a good receiver's noise to all it can take

// hidden, tall, radio, volume: what this browser chose. dock, tab: the two elements, of which one shows at most. shows: "dock",
// "tab", "page" on a phone that has it open, or "" on one that hasn't. box, picture, tuner, places, hint, rest: the view that is
// painted, which is the dock (docked) but while a phone's page is open: its element, its waterfall, what one points at there
// (webSdrTuner), what paints the names, what it says while nothing plays, and where the keyboard goes when what it was on is gone.
// placed: the site's nodes with a frequency (webSdrPlaced). bookmarks: the site's, less any on a repeater's channel; playable: those
// in a mode that the Web SDR has, as far as is known. when: the connection, over all its tries (webSdrWhen). band, name: what is
// drawn and what the Web SDR calls itself, which both outlive a connection. listen, player: what is heard (webSdrListen) and the
// browser's sound (webSdrPlayer). frame, meter: the browser's, asked for to paint in, all of it and the squelch's bar alone. ahead:
// how far the dashboard's clock is ahead of this browser's, in ms, by what its replies say (app.js's api, webSdrAhead).
const webSdr = { hidden: false, tall: false, radio: "", volume: WEB_SDR_VOLUME, dock: null, tab: null, shows: null, box: null, picture: null, tuner: null, places: null, hint: "", rest: "", docked: null, placed: [], bookmarks: [], playable: [], when: null, listen: null, player: null, band: null, name: "", frame: 0, meter: 0, phone: null, ahead: 0 };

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
      if (["off", "watching"].includes(webSdr.when.state)) webSdr.picture.clear();
      webSdrPaint();
    },
    band: (band) => {
      webSdr.listen.band(band);
      if (band) webSdrShowBand(band);
    },
    line: (levels) => {
      webSdr.picture.add(levels, webSdr.when.link.settings);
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

// The site's nodes that have a place on a Web SDR, for the Admin page's tab too.
function webSdrRepeaters() {
  return webSdrPlaced((state.boot.nodes || []).map(({ id, label, frequency }) => ({ name: labelBesideFrequency(id) || label || id, frequency })));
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
  const docked = { box: dock, ...waterfall, places: webSdrPaintScale, hint: "Click a repeater or the waterfall to listen", rest: ".web-sdr-taller" };
  Object.assign(webSdr, { dock, tab, docked, ...docked });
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

// The switch between radios, and the words for one that stopped working.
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

// What plays and in which mode, Listen or Stop, the volume if there is one, and the squelch or, in a digital mode, who talks.
// Why nothing plays is a line below what plays, and so are the `notes`, so that none of them needs room of its own in the dock.
function webSdrSoundPart(notes = [], ...volume) {
  const now = webSdrEl("span", "web-sdr-now", webSdrEl("span"));
  const why = webSdrEl("span", "web-sdr-why");
  for (const part of [now, why]) part.setAttribute("role", "status");
  const playing = webSdrEl("span", "web-sdr-playing", now, webSdrEl("span", "web-sdr-note", why, ...notes));
  const play = webSdrButton("Listen", () => (webSdr.listen.active ? webSdr.listen.stop() : webSdr.listen.play()));
  play.classList.add("web-sdr-play");
  const mode = webSdrEl("select", "web-sdr-mode");
  mode.title = "Mode";
  mode.setAttribute("aria-label", "Mode");
  mode.addEventListener("change", () => webSdr.listen.mode(WEB_SDR_MODES.find(({ key }) => key === mode.value)));
  return webSdrEl("span", "web-sdr-sound", playing, mode, play, ...volume, webSdrSquelchPart(), webSdrCallsPart());
}

// Who talks on a digital frequency: a line for each call, and apart from them what a screen reader is told, which is less often.
function webSdrCallsPart() {
  const said = webSdrEl("span", "visually-hidden");
  said.setAttribute("role", "status");
  return webSdrEl("span", "web-sdr-calls", said, webSdrEl("span", "web-sdr-calls-now"));
}

// Fills it with a page's calls, and with what to say of them (webSdrListen's `calls` and `spoken`).
function webSdrPaintCalls(part, { calls, spoken }) {
  const [said, now] = part.children;
  if (said.textContent !== spoken) said.textContent = spoken; // or a screen reader says it again
  const same = calls.length === now.children.length && calls.every(({ whole }, index) => whole === now.children[index].title);
  if (!same) now.replaceChildren(...calls.map(webSdrCallEl));
}

// One call (webSdrCall) in a line. All of it is strangers' text.
function webSdrCallEl({ slot, who, to, via, whole }) {
  const parts = [[slot, "web-sdr-call-slot"], [who, "web-sdr-call-who"], [[to, via].filter(Boolean).join(" · "), "web-sdr-call-to"]];
  const line = webSdrEl("span", "web-sdr-call", ...parts.filter(([text]) => text).flatMap(([text, name]) => [webSdrEl("span", name, text), " "]));
  line.title = whole; // where it is cut off
  line.classList.toggle("second", slot === "Slot 2"); // so that one that ends doesn't move the other
  return line;
}

function webSdrVolume() {
  const volume = webSdrEl("input", "web-sdr-volume");
  Object.assign(volume, { type: "range", min: 0, max: 100, step: 5, value: Math.round(webSdr.volume * 100), title: "Volume" });
  volume.setAttribute("aria-label", "Volume");
  volume.addEventListener("input", () => webSdr.listen.turn(volume.value / 100, false));
  volume.addEventListener("change", () => {
    webSdr.listen.turn(volume.value / 100);
    webSdrRemember({ volume: webSdr.listen.audible });
  });
  return volume;
}

// The squelch's slider, with the level on the channel behind it, and Auto.
function webSdrSquelchPart() {
  const level = webSdrEl("input", "web-sdr-level");
  Object.assign(level, { type: "range", min: WEB_SDR_SQUELCH.least, max: WEB_SDR_SQUELCH.most, step: 1, title: "Squelch. The bar is the signal" });
  level.setAttribute("aria-label", "Squelch");
  level.addEventListener("input", () => webSdr.listen.squelchTo(Number(level.value) <= WEB_SDR_SQUELCH.least ? WEB_SDR_OPEN : Number(level.value)));
  const meter = webSdrEl("span", "web-sdr-meter", webSdrEl("span"));
  meter.setAttribute("aria-hidden", "true"); // it never stands still
  const auto = webSdrButton("Auto", () => webSdr.listen.squelchTo(null));
  auto.classList.add("web-sdr-auto");
  auto.title = "The squelch sets itself, a little above the noise beside the frequency";
  const name = webSdrEl("span", "", "Squelch");
  name.setAttribute("aria-hidden", "true"); // the slider has it
  return webSdrEl("span", "web-sdr-squelch", name, webSdrEl("span", "web-sdr-slide", meter, level), auto);
}

// A frequency as it is written here: the name of what is there, if anything, the frequency, and the mode it is heard in.
function webSdrNamed(frequency, mode = webSdrModeAt(frequency)) {
  const on = (place) => place.frequency === frequency;
  const names = webSdr.placed.find(on)?.names.join(", ") ?? webSdr.playable.find(on)?.name;
  return [names, webSdrChannel(frequency), mode.name].filter(Boolean).join(" ");
}

// The mode a click on a frequency listens in: a bookmark's own, and FM anywhere else.
function webSdrModeAt(frequency) {
  const bookmark = webSdr.playable.find((one) => one.frequency === frequency);
  return bookmark ? webSdrModeOf(webSdr.when.link, bookmark.mode) : WEB_SDR_FM;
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
    webSdr.places();
  });
}

// Whether there is a picture, and if not, why.
function webSdrPaintState() {
  const { box, when } = webSdr;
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
    const left = setup === document.activeElement;
    setup.hidden = when.state !== "unreachable";
    if (left && setup.hidden) again.focus();
  }
  if (again.hidden && tried) box.querySelector(webSdr.rest).focus();
  box.querySelector(".web-sdr-fall").classList.toggle("still", Boolean(when.words));
}

// The switch between radios, where there is more than one, and what to say after one stopped working.
function webSdrPaintRadios() {
  const { box, when: { radio } } = webSdr;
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

// What plays, or why it doesn't. It says that it plays only while it does.
function webSdrPaintSound() {
  const { box, band, listen, tuner, when } = webSdr;
  const { state: does, tuned, words, can } = listen;
  const named = tuned && can ? webSdrNamed(tuned.frequency, tuned.mode) : "";
  const hint = band && when.state === "watching" && !words ? webSdr.hint : "";
  const [start, end] = { on: ["🔊 ", ""], waiting: ["Tuning to ", "…"], muted: ["🔇 ", ", muted"] }[does] ?? ["", ""];
  const text = named ? `${start}${named}${end}` : hint;
  const now = box.querySelector(".web-sdr-now");
  now.classList.toggle("on", does === "on");
  now.classList.toggle("idle", !named);
  const [first] = now.children;
  if (first.textContent !== text) { // or a screen reader says it again
    first.textContent = first.title = text;
    if (named) {
      // To see, the mode is in the menu beside it. A long name is cut off, and the frequency never.
      const [channel, mode] = [webSdrChannel(tuned.frequency), ` ${tuned.mode.name}`];
      const name = text.slice(0, -`${channel}${mode}${end}`.length);
      first.replaceChildren(webSdrEl("span", "web-sdr-name", name.trimEnd()), webSdrEl("span", "", name.slice(name.trimEnd().length), channel, webSdrEl("span", "visually-hidden", mode), end));
    }
  }
  const why = box.querySelector(".web-sdr-why");
  if (why.textContent !== words) why.textContent = why.title = words;
  const play = box.querySelector(".web-sdr-play");
  play.textContent = listen.active ? "Stop" : "Listen";
  const volume = box.querySelector(".web-sdr-volume"); // the phone's page has none
  if (volume && Number(volume.value) !== Math.round(listen.volume * 100)) volume.value = listen.volume * 100; // Listen ends being muted
  const part = box.querySelector(".web-sdr-sound");
  const held = part.contains(document.activeElement);
  play.hidden = !named;
  if (volume) volume.hidden = !named;
  part.classList.toggle("tuned", Boolean(named));
  webSdrPaintModes(named ? tuned.mode : null);
  webSdrPaintSquelch(named ? tuned.mode : null);
  const calls = box.querySelector(".web-sdr-calls");
  calls.hidden = !named || tuned.mode.squelched;
  webSdrPaintCalls(calls, listen);
  if (held && !document.activeElement.getClientRects().length) box.querySelector(play.hidden ? webSdr.rest : ".web-sdr-mode").focus();
  for (const mark of box.querySelectorAll(".web-sdr-mark, .web-sdr-book")) {
    const here = Boolean(named) && Number(mark.dataset.frequency) === tuned.frequency;
    mark.classList.toggle("on", here && listen.active);
    if (here) mark.setAttribute("aria-current", "true");
    else mark.removeAttribute("aria-current");
  }
  box.querySelector(".web-sdr-tuned").classList.toggle("on", listen.active);
  tuner.paint();
}

// The menu of the modes that the Web SDR has, and the one that is tuned in any case.
function webSdrPaintModes(tuned) {
  const pick = webSdr.box.querySelector(".web-sdr-mode");
  pick.hidden = !tuned;
  if (!tuned) return;
  const modes = WEB_SDR_MODES.filter(({ key }) => key === tuned.key || webSdrHasMode(webSdr.when.link, key));
  if (!modes.some(({ key }) => key === tuned.key)) modes.push(tuned); // a bookmark can be in one of the Web SDR's own
  const same = modes.length === pick.length && modes.every(({ key }, index) => key === pick[index].value);
  if (!same) pick.replaceChildren(...modes.map(({ key, name }) => new Option(name, key))); // this would close it, if someone has it open
  pick.value = tuned.key;
}

// The squelch, in the modes that have one. Auto moves the slider too.
function webSdrPaintSquelch(tuned) {
  const part = webSdr.box.querySelector(".web-sdr-squelch");
  part.hidden = !tuned?.squelched;
  if (part.hidden) return;
  const { auto, level } = webSdr.listen.squelch;
  const slider = part.querySelector("input");
  if (level !== null && Number(slider.value) !== Math.round(level)) slider.value = level; // the browser keeps it between the ends
  const words = level === null ? "automatic" : level <= WEB_SDR_SQUELCH.least ? "open" : `${Math.round(level)} dB`;
  if (slider.getAttribute("aria-valuetext") !== words) slider.setAttribute("aria-valuetext", words);
  part.querySelector(".web-sdr-auto").setAttribute("aria-pressed", auto);
  webSdrPaintMeter();
}

// How strong the channel is, behind the slider. By itself, since it comes several times a second and nothing else changes with it.
function webSdrPaintMeter() {
  webSdr.meter = 0;
  const { least, most } = WEB_SDR_SQUELCH;
  const { signal, squelch: { level } } = webSdr.listen;
  const bar = webSdr.box.querySelector(".web-sdr-meter span");
  bar.style.width = `${signal === null ? 0 : Math.max(0, Math.min(1, (signal - least) / (most - least))) * 100}%`;
  bar.classList.toggle("heard", signal !== null && level !== null && signal > level);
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
  const { box, band, placed, when } = webSdr;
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

// A repeater's button, at its frequency.
function webSdrMark(frequency, names) {
  const channel = webSdrChannel(frequency);
  const mark = webSdrButton("", () => webSdr.listen.tune(frequency));
  mark.classList.add("web-sdr-mark");
  mark.append(webSdrEl("span", "", names.join(", ")), " ", webSdrEl("small", "", channel));
  mark.title = `${names.join(", ")} ${channel}`;
  mark.dataset.frequency = frequency;
  return mark;
}

function webSdrMarks() {
  const list = webSdrEl("ul", "web-sdr-marks");
  list.setAttribute("aria-label", "Repeaters in this band");
  return list;
}

// Puts the buttons of the repeaters in the band into their list: `here`, their places, and `marks`, the buttons.
function webSdrPaintMarks(list) {
  const here = webSdr.placed.filter(({ frequency }) => webSdrWithin(webSdr.band, frequency));
  const before = new Map([...list.querySelectorAll(".web-sdr-mark")].map((mark) => [mark.dataset.frequency, mark]));
  // One that was there stays the same element: a click on it may have begun, and the keyboard may be on it.
  const marks = here.map(({ frequency, names }) => before.get(String(frequency)) ?? webSdrMark(frequency, names));
  if (marks.length !== before.size || marks.some((mark) => !mark.parentNode)) list.replaceChildren(...marks.map((mark) => webSdrEl("li", "", mark)));
  return { here, marks };
}

// The scale's numbers, and above them the repeaters that are in the band, each with a line down to its frequency. Where
// repeaters are close together their names move aside, and the lines slant.
function webSdrPaintScale() {
  const { dock, band } = webSdr;
  const scale = dock.querySelector(".web-sdr-scale");
  const size = scale.clientWidth;
  if (!band || !size) return;
  const at = (frequency) => webSdrPlace(band, frequency) * size;
  const ticks = webSdrTicks(band, size).map(({ frequency, text }) => {
    const tick = webSdrEl("span", "web-sdr-tick", text);
    tick.style.left = `${at(frequency)}px`;
    return tick;
  });
  const list = scale.querySelector(".web-sdr-marks") ?? webSdrMarks();
  const { here, marks } = webSdrPaintMarks(list);
  for (const mark of marks) mark.style.width = ""; // as wide as it wants to be, to measure
  const lines = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  lines.setAttribute("class", "web-sdr-lines");
  lines.setAttribute("aria-hidden", "true");
  for (const old of scale.querySelectorAll(".web-sdr-lines, .web-sdr-tick")) old.remove();
  scale.prepend(lines, ...ticks);
  if (!list.isConnected) scale.append(list);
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
  webSdrPaintBookmarks(scale, lines, at);
}

// A bookmark's button: its name, and what shows of it under the mouse or the keyboard.
function webSdrBookmark({ frequency }) {
  const mark = webSdrEl("button", "web-sdr-book", webSdrEl("span", "web-sdr-book-name"), webSdrEl("span", "web-sdr-book-all"));
  mark.type = "button";
  mark.dataset.frequency = frequency;
  mark.addEventListener("click", () => {
    if (mark.getAttribute("aria-disabled") !== "true") webSdr.listen.tune(frequency, webSdrModeAt(frequency));
  });
  return mark;
}

// The bookmarks' place. There can be 200, so together they are one stop for the keyboard, with the arrows from one to the next.
function webSdrBooks() {
  const row = webSdrEl("div", "web-sdr-books");
  row.setAttribute("role", "toolbar");
  row.setAttribute("aria-label", "Bookmarks in this band");
  row.addEventListener("keydown", webSdrWalk);
  row.addEventListener("focusin", ({ target }) => webSdrStopAt(row, target));
  return row;
}

// Puts the site's bookmarks that are in the band in there, each with its words: `here`, the bookmarks, and `marks`, their buttons.
function webSdrPaintBooks(row) {
  const { band, bookmarks, when: { link } } = webSdr;
  webSdr.playable = bookmarks.filter(({ mode }) => webSdrHasMode(link, mode));
  const here = bookmarks.filter(({ frequency }) => webSdrWithin(band, frequency));
  row.hidden = !here.length;
  const before = new Map([...row.children].map((mark) => [mark.dataset.frequency, mark]));
  const marks = here.map((bookmark) => before.get(String(bookmark.frequency)) ?? webSdrBookmark(bookmark)); // as with the repeaters
  if (marks.length !== before.size || marks.some((mark) => !mark.parentNode)) row.replaceChildren(...marks);
  if (marks.length) webSdrStopAt(row, marks.find((mark) => mark.tabIndex === 0) ?? marks[0]);
  for (const [index, mark] of marks.entries()) {
    const { name, frequency, mode: key } = here[index];
    const mode = webSdrModeOf(link, key).name;
    const lacks = webSdr.playable.includes(here[index]) ? "" : webSdrLacks(key, mode);
    const words = [name, webSdrChannel(frequency), mode, lacks && `(${lacks})`].filter(Boolean).join(" ");
    if (mark.getAttribute("aria-label") === words) continue;
    mark.setAttribute("aria-label", words);
    mark.setAttribute("aria-disabled", String(Boolean(lacks)));
    const [short, all] = mark.children;
    const label = key === WEB_SDR_FM.key ? "" : mode;
    short.replaceChildren(name, ...(label && [" ", webSdrEl("small", "", label)]));
    // Under the mouse it says what a click gives. In the phone's list it is there all the time, and is a label.
    const given = webSdr.box === webSdr.dock ? mode : label;
    all.replaceChildren(name, " ", webSdrEl("small", "", [webSdrChannel(frequency), given].filter(Boolean).join(" ")), ...(lacks ? [" ", webSdrEl("span", "web-sdr-lacks", lacks)] : []));
  }
  return { here, marks };
}

// The quieter row: the bookmarks, each with a short line to its frequency.
function webSdrPaintBookmarks(scale, lines, at) {
  let row = scale.querySelector(".web-sdr-books");
  if (!row) {
    row = webSdrBooks();
    scale.append(row);
  }
  const { here, marks } = webSdrPaintBooks(row);
  scale.classList.toggle("booked", here.length > 0);
  if (!marks.length) return;
  const size = scale.clientWidth;
  const wide = marks.map((mark) => [...mark.children].map((words) => Math.ceil(words.getBoundingClientRect().width)));
  const places = webSdrRow(here.map(({ frequency }, index) => ({ at: at(frequency), width: wide[index][0] })), size, WEB_SDR_GAP);
  const top = row.offsetTop + row.offsetHeight;
  for (const [index, { left, width, named }] of places.entries()) {
    const [mark, to] = [marks[index], at(here[index].frequency)];
    mark.classList.toggle("tick", !named);
    mark.style.left = `${left}px`;
    mark.style.width = `${width}px`;
    mark.lastChild.style.left = `${Math.max(0, Math.min(size - wide[index][1], left + (width - wide[index][1]) / 2)) - left}px`;
    const line = document.createElementNS("http://www.w3.org/2000/svg", "line");
    const from = named ? Math.max(left + WEB_SDR_GAP, Math.min(left + width - WEB_SDR_GAP, to)) : left + width / 2;
    for (const [end, value] of Object.entries({ x1: from, y1: top, x2: to, y2: top + WEB_SDR_GAP })) line.setAttribute(end, value);
    line.setAttribute("class", "web-sdr-book-line");
    lines.append(line);
  }
}

// Which bookmark the keyboard comes to.
function webSdrStopAt(row, stop) {
  for (const mark of row.children) mark.tabIndex = mark === stop ? 0 : -1;
}

function webSdrWalk(event) {
  if (event.ctrlKey || event.altKey || event.metaKey || event.shiftKey) return;
  const marks = [...event.currentTarget.children];
  const now = marks.indexOf(event.target);
  const down = event.currentTarget.getAttribute("aria-orientation") === "vertical"; // the phone's list
  const next = { ArrowLeft: now - 1, ArrowRight: now + 1, ...(down && { ArrowUp: now - 1, ArrowDown: now + 1 }), Home: 0, End: marks.length - 1 }[event.key];
  if (next === undefined) return;
  event.preventDefault();
  marks[next]?.focus();
}

// After the window, the dock or the phone's page changed size.
function webSdrFit() {
  const { dock, tab, shows } = webSdr;
  if (!dock) return;
  const room = dock.hidden ? tab.offsetHeight : dock.offsetHeight;
  document.documentElement.style.setProperty("--web-sdr-room", `${room}px`);
  heardRoom(); // js/heard-panel.js: the page is as much longer, or shorter
  if (!["dock", "page"].includes(shows)) return;
  webSdr.picture.fit();
  webSdr.places();
}
