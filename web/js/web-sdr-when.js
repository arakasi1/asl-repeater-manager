// When the page is connected to the Web SDR (#398): the one place that decides to connect, to try again and to give up, and
// that knows what to say meanwhile. Whatever else lets go or comes back belongs here too, so that no two timers ever
// disagree. js/web-sdr-dock.js only says what the person and the browser do, and shows what comes of it.
//
// OpenWebRX+ bans an address for 12 hours after about five connections within a few seconds. Many pages can be at one
// address, and they all lose the Web SDR at the same moment. So everything done without a click is spread out at random,
// and nothing is tried in a tab nobody sees.
//
// Nothing here touches the page: a test gives it a clock and its random numbers (tests/test_web_sdr_page.py).
// Loaded after js/web-sdr-link.js and js/web-sdr-radio.js.

// The states, with what the dock says in each. "off" is a hidden dock.
const WEB_SDR_WORDS = {
  off: "",
  connecting: "Connecting…",
  watching: "",
  full: "The Web SDR is full.",
  banned: "The Web SDR isn't accepting connections from your address right now.",
  radioless: "The Web SDR has no radio available right now.",
  silent: "The Web SDR isn't sending a picture.",
  unreachable: "The Web SDR can't be reached.",
};
// All in ms, and where there are two, at random between them.
const WEB_SDR_SILENCE = 15_000; // without a waterfall line, which come several times a second
const WEB_SDR_ONCE_MORE = [0, 10_000]; // to the one try after a silence
const WEB_SDR_RETRY = [40_000, 80_000]; // to each other try
const WEB_SDR_SHOWN = [1000, 3000]; // to a try that is due as the tab shows, so that going through tabs wakes none

// `connect(on)` makes a connection (webSdrConnect). `page` is told of:
//   state()        `state` or its words changed
//   band(band)     as from the connection, and
//   line(levels)   the same; the first line after any other state comes right after state()
//   radios()       something about `radio` changed
// `visible` is whether the tab shows now, and `radio` the id of the radio the browser remembers.
function webSdrWhen(connect, page, { visible = true, radio = "", clock = WEB_SDR_CLOCK, random = Math.random } = {}) {
  let link = null; // the newest, which may have ended
  // One timer, for one thing at a time: the next try, or while there is a connection the next look at whether lines come.
  let timer = null;
  let due = false; // a try is, and waits for the tab to show
  let heard = 0; // when the last line came
  let again = false; // it connected once more after a silence, and no line has come since

  const when = {
    state: "off",
    get words() { return WEB_SDR_WORDS[when.state]; },
    get link() { return link; },
    radio: webSdrRadio(radio, (id) => link?.send("setsdr", { params: { sdr: id } })),

    // The dock opens.
    start() {
      if (when.state !== "off") return;
      say("connecting");
      go();
    },
    // It is hidden: everything ends at once.
    stop() {
      link?.close();
      clock.cancel(timer);
      due = again = false;
      say("off");
    },
    // Someone asks for a try, which is the only one a banned address gets.
    tryNow() {
      if (["off", "connecting", "watching"].includes(when.state)) return;
      say("connecting");
      go();
    },
    // The tab shows, or is hidden.
    see(shows) {
      visible = shows;
      if (shows && due) later(WEB_SDR_SHOWN);
    },
  };

  const say = (state) => {
    if (state === when.state) return;
    when.state = state;
    page.state();
  };
  const wait = (ms, act) => {
    clock.cancel(timer);
    timer = clock.after(ms, act);
  };
  // A try by itself. The words stay as they are until it has ended otherwise.
  const later = ([least, most]) => {
    due = false;
    wait(least + random() * (most - least), () => {
      if (visible) go();
      else due = true;
    });
  };
  const fail = (state) => {
    clock.cancel(timer);
    say(state);
    if (state !== "banned") later(WEB_SDR_RETRY);
  };

  const watch = () => {
    heard = clock.now();
    wait(WEB_SDR_SILENCE, look);
  };
  const look = () => {
    const left = WEB_SDR_SILENCE - (clock.now() - heard);
    if (left > 0) {
      wait(Math.min(left, WEB_SDR_SILENCE), look); // more than that is a computer's clock that was set back
      return;
    }
    link.close();
    if (link.reached !== "greeted") {
      fail("unreachable");
    } else if (again) {
      fail("silent");
    } else {
      again = true;
      say("connecting");
      later(WEB_SDR_ONCE_MORE);
    }
  };

  const go = () => {
    link?.close();
    due = false;
    when.radio.renew();
    link = connect({
      band(band) {
        if (band && when.state === "radioless") watch(); // one has returned
        when.radio.seen(link);
        page.band(band);
        page.radios();
      },
      line(levels) {
        if (when.state === "radioless") watch();
        heard = clock.now();
        again = false;
        say("watching");
        page.line(levels);
      },
      radios() {
        when.radio.seen(link);
        page.radios();
      },
      radioless() {
        clock.cancel(timer); // it says so when it has one again
        say("radioless");
      },
      closed: () => fail(["full", "banned"].includes(link.ended) ? link.ended : "unreachable"),
    });
    watch();
  };
  return when;
}
