// Picking a frequency on the Web SDR's waterfall (#400): a marker with the frequency under the mouse, the finger or, by the
// arrows, the keyboard, and a click or Enter on it. What a place on the picture means is js/web-sdr-band.js's to say.
//
// On a picture that runs down, a phone's (#405), a finger that moves means to scroll, so only a tap listens.

const WEB_SDR_NEAR = 8; // pixels from a mark in which a click means the mark
const WEB_SDR_NEAR_TOUCH = 16; // a finger is less exact
const WEB_SDR_DRAGGED = 10; // pixels a finger moves before it is a drag, which the browser makes no click of

// Lies over `fall`, the picture's box. `ask` has what it goes by: band(), places(), which are anything with a `frequency`, tuned(), a frequency or null,
// named(frequency), its words, and tune(frequency), which is told of a click. paint() shows a change of any of them. With
// `down` the picture runs down, its lowest frequency on top.
function webSdrTuner(fall, ask, down = false) {
  const words = webSdrEl("span");
  const aim = webSdrEl("div", "web-sdr-aim", words);
  const tuned = webSdrEl("div", "web-sdr-tuned");
  // To a screen reader the picture is a slider: the arrows move it, and it says the frequency and what is there.
  const over = webSdrEl("div", "web-sdr-tuner", tuned, aim);
  over.tabIndex = 0;
  over.setAttribute("role", "slider");
  over.setAttribute("aria-label", "Frequency on the waterfall. Enter listens");
  if (down) over.setAttribute("aria-orientation", "vertical");
  aim.hidden = over.hidden = true;
  fall.append(over);
  let at = null; // the frequency pointed at
  let keys = false; // by the keyboard, and not by the mouse or a finger
  let touch = false; // by a finger, as the last thing that pointed was. Safari's click doesn't say
  let finger = null; // where one went down

  const move = (element, frequency) => {
    const band = ask.band();
    element.hidden = !(band && frequency !== null && webSdrWithin(band, frequency));
    if (!element.hidden) element.style[down ? "top" : "left"] = `${webSdrPlace(band, frequency) * 100}%`;
  };
  const point = (frequency) => {
    at = frequency;
    words.textContent = ask.named(at);
    move(aim, at);
    const place = webSdrPlace(ask.band(), at);
    aim.classList.toggle("end", down ? place < 0.2 : place > 0.8); // the words go to its other side
    describe();
  };
  // Where the keyboard begins: at what was pointed at or is tuned, or else in the middle.
  const from = () => {
    const band = ask.band();
    const frequency = at ?? ask.tuned();
    return frequency !== null && webSdrWithin(band, frequency) ? frequency : webSdrRound(band, (band.low + band.high) / 2);
  };
  const describe = () => {
    const band = ask.band();
    const now = from();
    for (const [name, value] of [["min", webSdrMegahertz(band.low)], ["max", webSdrMegahertz(band.high)], ["now", webSdrChannel(now)], ["text", ask.named(now)]]) {
      over.setAttribute(`aria-value${name}`, value);
    }
  };
  // The frequency under the mouse or a finger, or null outside the picture.
  const under = ({ clientX, clientY }) => {
    const { left, right, top, bottom, width, height } = over.getBoundingClientRect();
    if (clientX < left || clientX > right || clientY < top || clientY > bottom) return null;
    return webSdrAim(ask.band(), down ? height : width, down ? clientY - top : clientX - left, ask.places(), touch ? WEB_SDR_NEAR_TOUCH : WEB_SDR_NEAR);
  };
  const follow = (event) => {
    keys = false;
    touch = event.pointerType === "touch";
    const frequency = under(event);
    if (frequency === null) leave();
    else point(frequency);
  };
  const leave = () => {
    at = null;
    aim.hidden = true;
  };

  over.addEventListener("pointermove", follow);
  over.addEventListener("pointerdown", (event) => {
    follow(event);
    finger = touch && !down ? event.clientX : null;
  });
  over.addEventListener("pointerup", (event) => {
    const dragged = finger !== null && Math.abs(event.clientX - finger) > WEB_SDR_DRAGGED;
    finger = null;
    const frequency = dragged ? under(event) : null;
    if (frequency !== null) ask.tune(frequency);
  });
  over.addEventListener("pointerleave", () => { if (!keys) leave(); });
  over.addEventListener("pointercancel", () => {
    finger = null;
    leave();
  });
  over.addEventListener("click", (event) => {
    const frequency = under(event);
    if (frequency !== null) ask.tune(frequency);
  });
  over.addEventListener("focus", () => {
    keys = over.matches(":focus-visible");
    if (keys) point(from());
  });
  over.addEventListener("blur", leave);
  over.addEventListener("keydown", (event) => {
    const way = { ArrowLeft: -1, ArrowRight: 1, ...(down && { ArrowUp: -1, ArrowDown: 1 }) }[event.key];
    if ((!way && event.key !== "Enter") || event.ctrlKey || event.altKey || event.metaKey) return;
    event.preventDefault();
    keys = true;
    if (way) point(webSdrNudge(ask.band(), from(), way, ask.places()));
    else if (!event.repeat) ask.tune(from());
  });

  return {
    paint() {
      const band = ask.band();
      over.hidden = !band; // nothing to point at, and nothing for the keyboard to stop on
      if (!band) return;
      if (at !== null && !webSdrWithin(band, at)) leave();
      move(tuned, ask.tuned());
      describe();
    },
  };
}
