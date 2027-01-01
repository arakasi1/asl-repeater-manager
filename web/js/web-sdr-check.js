// What the Admin page's Check finds out about the Web SDR (#403): it connects as the dock does, goes on only until it knows,
// and says what happened and what to do about it. Anything else an admin does with a connection of its own goes the same
// way, and has the same words for what went wrong.
//
// Nothing here touches the page: a test gives it a socket, a clock and the answer to the plain web request
// (tests/test_web_sdr_check.py). Loaded after js/web-sdr-link.js and js/web-sdr-when.js.

const WEB_SDR_STEP = 10_000; // ms for each: to connect, to be greeted, to get a picture, and for a plain web request
// From one connection to the next, however often someone presses: OpenWebRX+ bans an address for 12 hours after about five
// within a few seconds, and never at 2 seconds apart.
const WEB_SDR_APART = 2000;

// Each outcome's words. After the first five the address is right.
const WEB_SDR_FINDS = {
  works: "It works from this browser.",
  full: `${WEB_SDR_WORDS.full} It is set up right.`,
  banned: `${WEB_SDR_WORDS.banned} It is set up right.`,
  radioless: "This is an OpenWebRX Web SDR, but it has no radio available right now. The address is right; its owner has to look at the radio.",
  silent: "This is an OpenWebRX Web SDR, but it sent nothing after greeting. The address is right; try again in a few minutes.",
  old: "This Web SDR runs VERSION. The dashboard needs 1.2.0 or later.",
  other: "Something answers here, but not as an OpenWebRX Web SDR.",
  web: "A web server answers here, but it didn't accept the connection. It may not be OpenWebRX, the path may be wrong, or a proxy in front of it may not pass WebSockets.",
  nothing: "Nothing answered. Check the address and port, that it is running, and its HTTPS certificate.",
  mixed: "This page is HTTPS, so browsers won't connect to a plain HTTP Web SDR. It needs an HTTPS address.",
};
const WEB_SDR_RIGHT = new Set(["works", "full", "banned", "radioless", "silent"]);

function webSdrFinds(outcome, link) {
  return WEB_SDR_FINDS[outcome].replace("VERSION", () => (link?.version ? `version ${webSdrText(link.version)}` : "an unknown version"));
}

// What a Web SDR that works says of itself, as [label, text], without what it didn't say; [] for one that showed no band.
function webSdrFacts(link, band) {
  if (!band) return [];
  return [
    ["Name", webSdrText(link.details.receiver_name).trim()],
    ["Version", webSdrText(link.version)],
    ["Band", [band.name, webSdrRange(band)].filter(Boolean).join(", ")],
    ["Places taken", link.places ? `${link.places.taken} of ${link.places.all}` : ""],
  ].filter(([, text]) => text);
}

// Whether only people on some network can reach the address. It goes by the host as written, without looking a name up:
// the IPv4 ranges kept for private networks, shared ones (VPNs such as Tailscale), and names that are never public.
function webSdrPrivate(url, page) {
  const { hostname } = new URL(url, page);
  const [, first, second] = /^(\d+)\.(\d+)\.\d+\.\d+$/.exec(hostname)?.map(Number) ?? [];
  if (first !== undefined) {
    return first === 10 || first === 127 || (first === 192 && second === 168) || (first === 172 && second >= 16 && second <= 31)
      || (first === 169 && second === 254) || (first === 100 && second >= 64 && second <= 127);
  }
  return !hostname.includes(".") || /\.(local|localhost|lan|internal|home\.arpa)$/.test(hostname);
}

// All the checks made in one page, of the Web SDR at `url`. `answers(address, said)` makes a plain web request, says true or
// false for whether anything answered, and returns what ends it.
//   mixed              the browser won't connect from this page whatever is there, so there is nothing to check
//   run(done, enough)  connects, and disconnects as soon as it knows; done({ outcome, link, band }) is told once. The outcome is
//                      one of WEB_SDR_FINDS, and "works" once a picture has come. enough(link, band) says whether all that is
//                      wanted has come too, which is waited for no longer than for the picture. Returns what ends it unheard.
function webSdrChecks(url, page, answers, { open, clock = WEB_SDR_CLOCK } = {}) {
  const address = webSdrAddress(url, page);
  let last = -Infinity; // when it connected
  let quit = () => {};
  const checks = {
    mixed: address.startsWith("ws:") && new URL(page).protocol === "https:",
    run(done, enough = (link, band) => Boolean(band.name && link.places)) {
      quit();
      let link = null;
      let band = null;
      let pictured = false;
      let hush = null; // ends the plain web request
      let timer = null;
      let over = false;
      const stop = () => {
        over = true;
        clock.cancel(timer);
        link?.close();
        hush?.();
        hush = null;
      };
      const end = (outcome) => {
        if (over) return;
        stop();
        done({ outcome, link, band });
      };
      const wait = (ms, act) => {
        clock.cancel(timer);
        timer = clock.after(ms, act);
      };
      const look = () => {
        if (pictured && band && enough(link, band)) end("works");
      };
      // It took the connection and says no more.
      const settle = () => end(link.reached !== "greeted" ? "other" : pictured && band ? "works" : "silent");
      const ask = () => {
        link.close();
        wait(WEB_SDR_STEP, () => end("nothing"));
        hush = answers(new URL(url, page).href, (yes) => end(yes ? "web" : "nothing"));
      };
      const go = () => {
        last = clock.now();
        link = webSdrConnect(address, {
          reached: () => wait(WEB_SDR_STEP, settle),
          band(next) {
            band = next;
            look();
          },
          line() {
            pictured = true;
            look();
          },
          radios: look,
          places: look,
          modes: look,
          bookmarks: look,
          radioless: () => end("radioless"),
          closed() {
            if (["full", "banned", "old"].includes(link.ended)) end(link.ended);
            else if (link.reached) settle();
            else ask();
          },
        }, { open, clock });
        wait(WEB_SDR_STEP, ask);
      };
      // Never longer than that, whatever somebody does to the computer's clock.
      if (checks.mixed) wait(0, () => end("mixed"));
      else wait(Math.min(WEB_SDR_APART, Math.max(0, last + WEB_SDR_APART - clock.now())), go);
      quit = stop;
      return stop;
    },
  };
  return checks;
}
