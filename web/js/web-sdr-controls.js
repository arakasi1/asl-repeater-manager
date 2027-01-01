// What plays on the Web SDR and the controls beside it: the mode menu, Listen or Stop, the volume, the squelch and, in a digital
// mode, who talks (#400, #401, #406). Both views have them, the dock and a phone's page, so they are built once here and painted in
// whichever of the two shows (webSdr.view). What is heard is js/web-sdr-listen.js's to decide.
//
// Uses js/web-sdr-dock.js's state and helpers, and js/web-sdr-marks.js's names, only when called.

const WEB_SDR_SQUELCH = { least: -120, most: 0 }; // dB: the slider's ends, from below a good receiver's noise to all it can take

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

// Who talks on a digital frequency: a line for each call, and apart from them what a screen reader is told, which is less often.
function webSdrCallsPart() {
  const said = webSdrEl("span", "visually-hidden");
  said.setAttribute("role", "status");
  return webSdrEl("span", "web-sdr-calls", said, webSdrEl("span", "web-sdr-calls-now"));
}

// What plays, or why it doesn't. It says that it plays only while it does.
function webSdrPaintSound() {
  const { view: { box, tuner, hint: idle, home }, band, listen, when } = webSdr;
  const { state: does, tuned, words, can } = listen;
  const named = tuned && can ? webSdrNamed(tuned.frequency, tuned.mode) : "";
  const hint = band && when.state === "watching" && !words ? idle : "";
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
  if (held && !document.activeElement.getClientRects().length) box.querySelector(play.hidden ? home : ".web-sdr-mode").focus();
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
  const pick = webSdr.view.box.querySelector(".web-sdr-mode");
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
  const part = webSdr.view.box.querySelector(".web-sdr-squelch");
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
  const bar = webSdr.view.box.querySelector(".web-sdr-meter span");
  bar.style.width = `${signal === null ? 0 : Math.max(0, Math.min(1, (signal - least) / (most - least))) * 100}%`;
  bar.classList.toggle("heard", signal !== null && level !== null && signal > level);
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
