// When the page is connected to the Web SDR (#398, #399): the one place that decides to connect, to try again, to let go and
// to give up, and that knows what to say meanwhile. Whatever else lets go or comes back belongs here too, so that no two
// timers ever disagree. js/web-sdr-dock.js only says what the person and the browser do, and shows what comes of it.
//
// OpenWebRX+ bans an address for 12 hours after about five connections within a few seconds. Many pages can be at one
// address, and they all lose the Web SDR at the same moment. So everything done without a click is spread out at random,
// and nothing is tried in a tab nobody sees. What is done by clicks, one page does no more often than every WEB_SDR_APART.
//
// A page that is connected and that nobody listens to is only watching, and is a guest. It lets go when nobody looks at it,
// it makes room while fewer than a quarter of the places are free, and once an hour it leaves together with all the others:
// a radio goes back to its scheduled band only when everyone has been gone for a while. That was tried with a real one, where
// 5 seconds were too short and 20 enough. So they leave at one moment, by the dashboard's clock, which all of them know, and
// each comes back at its own.
//
// Nothing here touches the page: a test gives it a clock and its random numbers (tests/test_web_sdr_page.py,
// tests/test_web_sdr_letting_go.py). Loaded after js/web-sdr-link.js and js/web-sdr-radio.js.

// The states, with what the dock says in each. "off" is a hidden dock. In "connecting" the page may also wait for its tab to
// show, or for the one try after a silence.
const WEB_SDR_WORDS = {
  off: "",
  connecting: "Connecting…",
  watching: "",
  break: "A short break each hour lets the Web SDR return to its usual band.",
  paused: "Paused, since nobody has used this page for 4 hours.",
  busy: "The Web SDR is busy. Click a repeater to listen.",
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
const WEB_SDR_UNSEEN = 60_000; // in a hidden tab
const WEB_SDR_UNTOUCHED = 4 * 3_600_000;
const WEB_SDR_HOUR = 3_600_000;
const WEB_SDR_BREAK_AT = 5 * 60_000; // after each full hour
const WEB_SDR_BREAK = 20_000;
// From the break's end to each page's return. Six pages at one address would be banned about once in 3000 breaks, and with
// half of this once in 150, which is once a week.
const WEB_SDR_BACK = [0, 60_000];
// To a page's leaving while it is busy: 10 seconds, since each page that looks for room takes a place for a moment, and up to
// 5 more for each viewer there, so that one leaves about every 5 seconds and the others see it before they go too.
const WEB_SDR_LEAVE = 10_000;
const WEB_SDR_LEAVE_EACH = 5000;
const WEB_SDR_LEAVE_MOST = 60; // viewers that count for that
const WEB_SDR_LOOK_AGAIN = [200_000, 400_000]; // for room, after leaving because it was busy
const WEB_SDR_FROZEN = 1000; // later than it was to run, a timer says that the browser had stopped the page or the computer slept
const WEB_SDR_TICK = 5000; // at most from one look at all of these to the next: a computer that slept is late for each

// Whether fewer than a quarter of a Web SDR's places are free, or none at all where it has fewer than four. `places` are the
// connection's, with this page among those taken, or null.
function webSdrCrowded(places) {
  return places?.all > 0 && places.all - places.taken < Math.max(1, places.all / 4);
}

// How far the dashboard's clock is ahead of this browser's, in ms, going by a reply's Date, where `asked` and `now` are this
// browser's before and after. The Date has whole seconds and the reply took a moment, so that leaves some room, and what is
// `known` stays as long as it is in there: the clock that the break goes by shouldn't move about.
function webSdrAhead(known, date, asked, now) {
  const said = Date.parse(date);
  if (!Number.isFinite(said)) return known;
  const [least, most] = [said - now, said + 1000 - asked];
  return known >= least && known <= most ? known : (least + most) / 2;
}

// `connect(on)` makes a connection (webSdrConnect). `page` is told of:
//   state()        `state`, its words or `left` changed
//   band(band)     as from the connection, and
//   line(levels)   the same; the first line after any other state comes right after state()
//   radios()       something about `radio` changed
//   sound(data), meter(level), metadata(value), modes()   as from the connection (optional)
//   gone()         the connection has ended, this page let go of it, or it has no radio any more: what anyone had asked for on
//                  it is over, and a band that comes later is a new beginning (optional)
// `visible` is whether the tab shows now, and `radio` the id of the radio the browser remembers. `listening()` says whether
// someone listens, which spares the page everything but a dock that is hidden. `time()` is the dashboard's clock, in ms;
// without it there are no breaks.
function webSdrWhen(connect, page, { visible = true, radio = "", listening = () => false, time = null, clock = WEB_SDR_CLOCK, random = Math.random } = {}) {
  let link = null; // the newest, which may have ended
  let live = false; // it hasn't
  let coming = false; // somebody asked for a connection, which is made as soon as it may be
  let last = -Infinity; // when it last connected
  let due = false; // a try is, and waits for the tab to show
  let again = false; // it connected once more after a silence, and no line has come since
  let crowded = false; // it left for want of room or found none, so it stays only where there is some
  let shown = 0; // the countdown, as the page was last told
  // What is waited for: each since when and for how long, or null. One timer serves them all, and arm() sets it.
  let timer = null;
  let next = null; // the next try
  let quiet = null; // no line came
  let moving = null; // the radio that was asked for
  let unseen = null; // the tab is hidden
  let untouched = null; // nobody uses the page
  let leaving = null; // it is busy, and this is when this page makes room

  const when = {
    state: "off",
    get words() { return WEB_SDR_WORDS[when.state]; },
    // Seconds until the page is back from a break, else 0.
    get left() { return when.state === "break" && next ? Math.max(0, Math.ceil(left(next) / 1000)) : 0; },
    get link() { return link; },
    // Whether `link` still goes on.
    get live() { return live; },
    // Whether the connection that someone asked for is still to be made.
    get coming() { return coming; },
    radio: webSdrRadio(radio, (id) => {
      link?.send("setsdr", { params: { sdr: id } });
      if (!live) return; // it is asked for on the next connection
      moving = span(WEB_SDR_MOVING);
      arm();
    }),

    // The dock opens.
    start() {
      if (when.state !== "off") return;
      unseen = span(WEB_SDR_UNSEEN);
      untouched = span(WEB_SDR_UNTOUCHED);
      come();
    },
    // It is hidden: everything ends at once.
    stop() {
      const asked = coming;
      coming = false;
      letGo();
      if (asked) page.gone?.();
      next = null;
      due = again = crowded = false;
      say("off");
      arm();
    },
    // Someone asks for a try, which is the only one a banned address gets and the only way out of a pause. Without listening
    // it waits for the end of a break like any other.
    tryNow() {
      const waits = ["connecting", "break"].includes(when.state);
      if (["off", "watching"].includes(when.state) || (waits && (live || !listening()))) return;
      when.touch();
      come();
    },
    // The tab shows, or is hidden.
    see(shows) {
      visible = shows;
      if (when.state === "off") return;
      if (!shows) {
        unseen = span(WEB_SDR_UNSEEN);
      } else {
        when.touch(); // somebody went to it
        if (due) later(WEB_SDR_SHOWN);
      }
      arm();
    },
    // Someone uses the page: a click, a key, the mouse. This comes a hundred times a second, so it leaves the timer alone.
    touch() { untouched = span(WEB_SDR_UNTOUCHED); },
  };

  const span = (ms) => ({ since: clock.now(), ms });
  const left = (one) => {
    one.since = Math.min(one.since, clock.now()); // a computer's clock that was set back
    return one.since + one.ms - clock.now();
  };
  const between = ([least, most]) => least + random() * (most - least);

  const say = (state) => {
    if (state === when.state) return;
    when.state = state;
    shown = when.left;
    page.state();
  };
  const letGo = () => {
    const went = live;
    link?.close();
    live = false;
    quiet = leaving = moving = null;
    if (went) page.gone?.();
  };
  // A try by itself. The words stay as they are until it has ended otherwise.
  const later = (range, after = 0) => {
    due = false;
    next = span(after + between(range));
  };
  const fail = (state) => {
    letGo();
    if (state !== "banned") later(WEB_SDR_RETRY);
    say(state);
  };

  // Since the last break began, where there are any for this page.
  const sinceBreak = () => {
    if (!time || listening()) return Infinity;
    const ms = (time() - WEB_SDR_BREAK_AT) % WEB_SDR_HOUR;
    return ms < 0 ? ms + WEB_SDR_HOUR : ms;
  };

  // What is waited for now: [ms until then, what happens then], ...
  const waits = () => {
    if (["off", "banned", "paused"].includes(when.state)) return [];
    const found = [];
    if (!listening()) {
      if (visible) found.push([left(untouched), pause]);
      else if (live) found.push([left(unseen), hide]);
      if (live && time) found.push([sinceBreak() < WEB_SDR_BREAK ? 0 : WEB_SDR_HOUR - sinceBreak(), go]);
      if (leaving) found.push([left(leaving), makeRoom]);
    }
    if (quiet) found.push([left(quiet), silence]);
    if (moving && when.radio.asked) found.push([left(moving), stay]);
    if (next) found.push([left(next), attempt]);
    return found;
  };
  const arm = () => {
    clock.cancel(timer);
    if (listening() && when.state !== "off") { // whoever stops counts as watching from then on
      unseen = span(WEB_SDR_UNSEEN);
      untouched = span(WEB_SDR_UNTOUCHED);
    }
    if (listening() || when.state !== "watching" || !webSdrCrowded(link.places)) leaving = null;
    else leaving ??= span(WEB_SDR_LEAVE + random() * WEB_SDR_LEAVE_EACH * Math.min(link.places.taken, WEB_SDR_LEAVE_MOST));
    if (when.left !== shown) {
      shown = when.left;
      page.state();
    }
    const soon = waits().map(([ms]) => ms);
    if (!soon.length) return;
    if (shown) soon.push(left(next) - 1000 * (shown - 1)); // its next second
    const ms = Math.max(0, Math.ceil(Math.min(WEB_SDR_TICK, ...soon)));
    const at = clock.now() + ms;
    timer = clock.after(ms, () => {
      // A phone stops a page that it doesn't show. When that runs again, this comes first and the lines that came meanwhile
      // after it, so they get a moment to be read before it is called a silence.
      if (quiet && clock.now() - at > WEB_SDR_FROZEN && left(quiet) < WEB_SDR_TICK) quiet = span(WEB_SDR_TICK);
      waits().find(([ms]) => ms <= 0)?.[1]();
      arm();
    });
  };

  const pause = () => {
    letGo();
    next = null;
    due = false;
    say("paused");
  };
  const hide = () => {
    letGo();
    due = true;
    say("connecting");
  };
  const makeRoom = () => {
    letGo();
    crowded = true;
    later(WEB_SDR_LOOK_AGAIN);
    say("busy");
  };
  // For one that came back to look for room: at once, before it shows anything. It is among those the Web SDR counts, so where
  // it stays, one place more than the quarter was free.
  const leftForWantOfRoom = () => {
    if (!crowded || listening() || !webSdrCrowded(link.places)) return false;
    makeRoom();
    arm();
    return true;
  };
  const silence = () => {
    link.close();
    if (link.reached !== "greeted") {
      fail("unreachable");
    } else if (again) {
      fail("silent");
    } else {
      again = true;
      letGo();
      later(WEB_SDR_ONCE_MORE);
      say("connecting");
    }
  };
  // The radio that was asked for doesn't come, so the viewer stays where they are.
  const stay = () => {
    moving = null;
    when.radio.late();
    page.radios();
  };
  const attempt = () => {
    next = null;
    if (visible || coming) {
      go();
    } else {
      due = true;
      if (when.state === "break") say("connecting");
    }
  };

  // Connects for somebody who asked for it: at once, or as soon as WEB_SDR_APART has gone by since the last connection. Clicks
  // would otherwise get an address banned in seconds.
  const come = () => {
    say("connecting");
    coming = true;
    const wait = Math.min(WEB_SDR_APART, last + WEB_SDR_APART - clock.now()); // never longer, whatever the clock was set to
    if (wait > 0) {
      letGo();
      due = false;
      next = span(wait);
    } else {
      go();
    }
    arm();
  };

  // Connects, or in a break waits for its end and then for this page's own moment. What was connected ends either way. Those
  // who left for the break come back to their places first, so one that waits for a place looks again later than that.
  const go = () => {
    letGo();
    coming = false;
    due = false;
    next = null;
    const since = sinceBreak();
    if (when.state === "busy" && since < WEB_SDR_BREAK + WEB_SDR_BACK[1]) {
      later(WEB_SDR_LOOK_AGAIN);
      return;
    }
    if (since < WEB_SDR_BREAK) {
      later(WEB_SDR_BACK, WEB_SDR_BREAK - since);
      if (["connecting", "watching", "radioless"].includes(when.state)) say("break");
      return;
    }
    if (when.state === "break") say("connecting");
    when.radio.renew();
    live = true;
    last = clock.now();
    quiet = span(WEB_SDR_SILENCE);
    link = connect({
      band(band) {
        if (band && when.state === "radioless") { // one has returned
          quiet = span(WEB_SDR_SILENCE);
          arm();
        }
        when.radio.seen(link);
        page.band(band);
        page.radios();
      },
      line(levels) {
        if (leftForWantOfRoom()) return;
        quiet = span(WEB_SDR_SILENCE);
        again = crowded = false;
        if (when.state !== "watching") {
          say("watching");
          arm();
        }
        page.line(levels);
      },
      sound(data) {
        // Someone who hears something isn't cut off because no picture comes.
        if (quiet && listening()) quiet = span(WEB_SDR_SILENCE);
        page.sound?.(data);
      },
      meter: (level) => page.meter?.(level),
      metadata: (value) => page.metadata?.(value),
      modes: () => page.modes?.(),
      places() {
        if (!leftForWantOfRoom()) arm();
      },
      radios() {
        when.radio.seen(link);
        page.radios();
      },
      radioless() {
        quiet = null; // it says so when it has one again
        page.gone?.();
        say("radioless");
        arm();
      },
      closed() {
        if (link.ended === "full") crowded = true;
        // One that waits for room hasn't learned anything new, and looking more often would keep taking the last places.
        if (link.ended === "full" && when.state === "busy") makeRoom();
        else fail(["full", "banned"].includes(link.ended) ? link.ended : "unreachable");
        arm();
      },
    });
  };
  return when;
}
