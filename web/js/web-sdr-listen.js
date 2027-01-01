// Listening to a Web SDR (#400): what is tuned, whether it may be heard, and what the Web SDR is told and when. js/web-sdr-when.js
// has the connection, js/web-sdr-player.js the browser's sound, and the page only says what someone did and shows `state`,
// `tuned` and `words`.
//
// Nothing is ever heard without a click, or Enter. A click asks for sound on one connection and one radio, and that is over
// with either of them: after a retry, a break or a pause there is another connection, and nobody has asked for anything on it.
// So no list of cases is needed, and whatever makes the page connect again can't make it play.
//
// The Web SDR has no way to end the audio but to end the connection. Stop closes the squelch fully, which a real one was seen
// to obey within half a second, and until then nothing that comes is played.
//
// The squelch (#401, js/web-sdr-squelch.js) is the Web SDR's to apply. As long as Auto doesn't know the noise, for the first
// third of a second of a band, it is closed: a moment of silence, where an open one would begin with hiss.
//
// Nothing here touches the page: a test gives it a player and a clock (tests/test_web_sdr_listening.py,
// tests/test_web_sdr_squelch.py, tests/test_web_sdr_calls.py). Loaded after js/web-sdr-when.js, js/web-sdr-sound.js,
// js/web-sdr-modes.js, js/web-sdr-squelch.js and js/web-sdr-call.js.

// ms after tuning in which what comes is still from before: a real one took up to 100, and the network takes some.
const WEB_SDR_OLD = 200;
// ms after tuning in which what comes can be hiss that is behind a closed squelch: a real one lets 0.4 s more through after each
// time it is tuned, and the network takes some. Somebody who talks is heard sooner, as soon as the meter says so.
const WEB_SDR_TAIL = 1500;
const WEB_SDR_PACE = 200; // ms from one change of the squelch to the next: a Web SDR may drop a viewer that sends too much
const WEB_SDR_ALLOWED = 1000; // ms for the browser to start the sound after a click
const WEB_SDR_MOVING = 5000; // ms to wait for the radio that was asked for, which may never come
const WEB_SDR_RESUMES = 60_000; // ms after the browser stopped it in which it may go on without a click

// `when` is the page's connection (webSdrWhen), which has to pass on band(), line(), meter(), metadata(), radios(), sound() and
// gone(), and whose `listening` is `active` here. `player` is the browser's sound (webSdrPlayer); browser() is to be called when
// it starts or stops by itself. `changed()` is told of anything new to show. `volume` is the last one that could be heard, from 0 to 1.
//   state    "off"      nobody has asked for anything, or it is over
//            "waiting"  for the connection, or for its band
//            "on"       it plays, or is silent because nobody talks
//            "muted", "blocked"   the volume is at 0; the browser doesn't let it play
function webSdrListen(when, player, changed, { volume = 1, clock = WEB_SDR_CLOCK } = {}) {
  let sound = webSdrSound();
  let band = null;
  let shown = null; // the last one there was
  let volumeNow = volume;
  const squelch = webSdrSquelch(clock);
  const calls = webSdrCalls(() => changed(), clock);
  let place = null; // the radio and the range of the last band there was
  let pacing = null; // the timer until the squelch may change again
  // What a click has asked for, until it is over:
  //   link, radio       the connection and the radio it is for, each null until it is known
  //   since             when it was tuned, or null before that and while the band changes
  //   tuned             whether it has been
  //   level             the squelch that the Web SDR was told
  //   meter             the level on the channel in dB, by its own meter, or null before the first
  //   patient           whether it still waits for the browser's chosen radio
  //   ran, blocked      whether the browser has let it play, and when it stopped doing so, or null
  let asked = null;
  let told = null; // the mode in which the Web SDR sends audio on this connection, or null while it was told not to
  let timer = null; // the browser's second to start, or its minute to go on
  let why = ""; // it isn't heard: "moved" or "blocked"

  const listen = {
    tuned: null, // { frequency, mode }: what Listen plays. It stays until something else is clicked
    get state() {
      if (!asked) return "off";
      if (asked.blocked !== null) return "blocked";
      if (!volumeNow) return "muted";
      return asked.tuned ? "on" : "waiting";
    },
    // Whether someone listens, which spares the page every timer that lets go (js/web-sdr-when.js).
    get active() { return ["waiting", "on"].includes(listen.state); },
    get words() {
      if (why === "blocked") return "Your browser stopped the sound";
      return why === "moved" && shown ? `Audio stopped: the radio moved to ${shown.name || webSdrRange(shown)}.` : "";
    },
    // Whether Listen would have something to play, as far as is known.
    get can() { return Boolean(listen.tuned && (!shown || webSdrWithin(shown, listen.tuned.frequency))); },
    get volume() { return volumeNow; },
    // The squelch: whether it sets itself, and its level in dB, or null while Auto doesn't know it yet.
    get squelch() { return { auto: squelch.auto, level: squelch.level }; },
    // The level on the channel in dB, or null while there is none to show.
    get signal() { return asked?.meter ?? null; },
    // The digital calls on the frequency (webSdrCall), and what a screen reader is to say of them.
    get calls() { return calls.now; },
    get spoken() { return calls.spoken; },

    // Someone clicks a frequency.
    tune(frequency, mode = WEB_SDR_FM) {
      const same = listen.tuned?.frequency === frequency && listen.tuned.mode.key === mode.key;
      if (same && listen.active) return; // it would only be a gap
      listen.tuned = { frequency, mode };
      listen.play();
    },
    // Someone picks another mode for what is tuned. Whether it plays stays as it is.
    mode(mode) {
      if (!listen.tuned || listen.tuned.mode.key === mode.key) return;
      listen.tuned = { ...listen.tuned, mode };
      if (asked && asked.since !== null) {
        player.silence();
        calls.clear();
        asked.since = null;
        start();
      }
      changed();
    },
    // Someone sets the squelch by hand, or with null gives it back to Auto. By hand it stays there for other frequencies too,
    // until the band changes.
    squelchTo(level) {
      squelch.by(level);
      if (asked && asked.since !== null) {
        aim(true);
        press();
      }
      changed();
    },
    // Someone presses Listen. It connects at once where there is no connection.
    play() {
      if (!listen.tuned) return;
      why = "";
      if (!volumeNow) listen.turn(volume);
      player.silence();
      calls.clear();
      player.volume(volumeNow);
      player.open();
      asked = { link: null, radio: null, since: null, tuned: false, level: null, meter: null, patient: true, ran: player.runs, blocked: null };
      when.tryNow();
      if (!when.live) { // the dock is hidden
        over();
        return;
      }
      asked.link = when.link;
      wait(WEB_SDR_ALLOWED, () => {
        wait(WEB_SDR_MOVING - WEB_SDR_ALLOWED, () => {
          asked.patient = false;
          start();
        });
        asked.ran = true; // it had its time
        listen.browser();
      });
      start();
      changed();
    },
    // Someone presses Stop, or something else on the page wants quiet. The waterfall and the frequency stay.
    stop: () => over(),
    // The volume, from 0 to 1. At 0 nobody listens. While a slider moves it isn't settled yet: on the way down to 0 it passes
    // what nobody would want back.
    turn(part, settled = true) {
      volumeNow = part;
      if (part && settled) volume = part;
      player.volume(part);
      changed();
    },
    // The last volume that could be heard: what a browser is to remember.
    get audible() { return volume; },
    // Someone comes back to the page.
    back() {
      if (asked && asked.blocked !== null && !late()) player.open();
    },
    // The player started or stopped. What it was told to do comes here too, a moment later.
    browser() {
      if (!asked) return;
      if (late()) {
        over("blocked");
      } else if (player.runs) {
        asked.ran = true;
        if (asked.blocked === null) return;
        asked.blocked = null;
        why = "";
        clock.cancel(timer);
        changed();
      } else if (asked.blocked === null && asked.ran) {
        player.silence();
        asked.blocked = clock.now();
        why = "blocked";
        wait(WEB_SDR_RESUMES, () => over("blocked"));
        changed();
      }
    },

    // From the connection.
    band(next) {
      // Another range is another center, so what comes now is from some other frequency. Mostly a null comes in between.
      if (asked && (next?.low !== band?.low || next?.high !== band?.high || (asked.radio ?? asked.link?.radio) !== asked.link?.radio)) {
        player.silence();
        calls.clear();
        asked.since = null;
      }
      if (next?.low !== band?.low || next?.high !== band?.high) squelch.forget();
      band = next;
      shown = next ?? shown;
      if (next) {
        const here = JSON.stringify([when.link.radio, next.low, next.high]);
        if (place !== null && place !== here) squelch.by(null);
        place = here;
      }
      if (why === "moved" && listen.can) why = ""; // it is back
      start();
      changed();
    },
    line(levels) {
      if (!band) return;
      squelch.line(levels, band);
      if (asked && asked.since !== null && aim()) {
        press();
        changed();
      }
    },
    meter(level) {
      if (asked && asked.since !== null && passed(asked.since, WEB_SDR_OLD)) asked.meter = level;
    },
    metadata(value) {
      if (asked && asked.since !== null && passed(asked.since, WEB_SDR_OLD)) calls.hear(value, listen.tuned.mode);
    },
    radios: () => start(),
    sound(data) {
      calls.sound();
      const samples = sound.hear(data, when.link.settings.audio_compression);
      if (samples.length && listen.state === "on" && asked.since !== null && passed(asked.since, WEB_SDR_OLD) && wanted()) player.play(samples);
    },
    gone() {
      sound = webSdrSound();
      band = null;
      if (asked?.link) over(why); // one without is waiting for the connection that this one makes way for
      told = null;
    },
  };

  const wait = (ms, act) => {
    clock.cancel(timer);
    timer = clock.after(ms, act);
  };
  // Whether so many ms have gone by. One that was set back in between counts as if they had, or it could take hours.
  const passed = (since, ms) => Math.abs(clock.now() - since) >= ms;
  // The minute is over, which a computer that slept learns first from its clock.
  const late = () => asked.blocked !== null && passed(asked.blocked, WEB_SDR_RESUMES);
  const aim = (anew) => listen.tuned.mode.squelched && squelch.aim(band, listen.tuned.frequency, listen.tuned.mode, anew);
  const level = () => (listen.tuned.mode.squelched ? squelch.level ?? WEB_SDR_CLOSED : WEB_SDR_OPEN);
  // Whether what comes is meant to be heard, and not just what a closed squelch lets through after tuning.
  const wanted = () => asked.level === WEB_SDR_OPEN || (asked.meter !== null && asked.meter > asked.level) || passed(asked.since, WEB_SDR_TAIL);
  // Tells the Web SDR of another squelch: the first change at once, and then no more often than WEB_SDR_PACE, the last one too.
  const press = () => {
    if (pacing || !asked || asked.since === null || level() === asked.level) return;
    asked.level = level();
    when.link.send("dspcontrol", { params: { squelch_level: asked.level } });
    pacing = clock.after(WEB_SDR_PACE, () => {
      pacing = null;
      press();
    });
  };
  const tell = ({ key: mod, low: low_cut, high: high_cut }) => ({ mod, low_cut, high_cut, secondary_mod: false });

  // Tunes, once the band is there and the viewer is on the radio this browser keeps to.
  const start = () => {
    if (!asked?.link || asked.since !== null || !band) return;
    if (when.radio.moving && asked.patient) return;
    const { link } = asked;
    const { frequency, mode } = listen.tuned;
    if (asked.radio !== null && asked.radio !== link.radio) {
      over();
      return;
    }
    if (!webSdrWithin(band, frequency)) {
      over("moved");
      return;
    }
    aim(true);
    Object.assign(asked, { radio: link.radio, tuned: true, since: clock.now(), level: level(), meter: null });
    told = mode;
    link.send("connectionproperties", { params: { output_rate: WEB_SDR_RATE, hd_output_rate: 48_000 } });
    // The squelch goes first: a setting that the Web SDR won't take makes it leave out the rest, without a word.
    link.send("dspcontrol", { params: { squelch_level: asked.level, offset_freq: Math.round(frequency - link.settings.center_freq), ...tell(mode) } });
    link.send("dspcontrol", { action: "start" }); // after a move to another radio nothing plays without, and otherwise it does no harm
    changed();
  };

  // Nobody listens any more, for a reason that is to be said or for none.
  const over = (reason = "") => {
    why = reason;
    calls.clear();
    if (asked) {
      asked = null;
      clock.cancel(timer);
      player.rest();
    }
    if (told) { // on a connection that has ended, nothing goes out
      when.link.send("dspcontrol", { params: { squelch_level: WEB_SDR_CLOSED } });
      if (!told.squelched) when.link.send("dspcontrol", { params: tell(WEB_SDR_FM) });
      told = null;
    }
    changed();
  };
  return listen;
}
