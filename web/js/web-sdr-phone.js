// The Web SDR on a phone (#405): no dock, but a link above the map. It opens a full page with the band down the side and the
// repeaters and bookmarks in a list beside it, to tap and hear. Nothing is connected before that, and leaving it ends everything.
//
// It is a view of the live dashboard, at ?view=web-sdr, and not a page that loads as Admin does (js/pages.js): the dashboard stays
// as it was below it, alerts and all, and opening it takes no second load. The address alone says whether it is open, so the
// phone's own Back leaves it and a reload keeps it. A window that is no phone gets the dock instead, whatever the address says.
//
// The list isn't at the signals' height, since it can hold 200 bookmarks and a finger needs 44 pixels for each. The scale beside the
// waterfall has the repeaters' frequencies written at their places, as the list has them, and a line for each bookmark.
//
// js/web-sdr-dock.js has the connection and the sound, and with js/web-sdr-controls.js and js/web-sdr-marks.js all that both views
// show; here is only what is the page's own.

const WEB_SDR_LABEL = 14; // pixels: a frequency on the page's scale, and from one to the next
const WEB_SDR_LABEL_ROOM = 56; // from one of the scale's own numbers to the next, at least

// link: the one above the map. top: how far the dashboard was scrolled. leaving: the browser was asked to go back.
const webSdrPhone = { link: null, top: 0, leaving: false };

// Whether the address says that it is open.
function webSdrPhoneAsked() {
  return new URLSearchParams(location.search).get("view") === "web-sdr";
}

// The dashboard's address with the page open or not, and the nodes that are chosen in it as they are.
function webSdrPhoneHref(open) {
  const url = new URL(location.href);
  if (open) url.searchParams.set("view", "web-sdr");
  else url.searchParams.delete("view");
  return url.href;
}

function webSdrPhoneWire() {
  const link = webSdrEl("a", "web-sdr-link", webSdrEl("span", "", "📻 Web SDR ", webSdrEl("small", "", "See and hear the band")), webSdrEl("span", "", "›"));
  link.lastChild.setAttribute("aria-hidden", "true");
  link.hidden = true;
  link.addEventListener("click", (event) => {
    if (!webSdrPlainClick(event)) return;
    webSdrPhone.top = scrollY;
    history.pushState({ webSdr: true }, "", webSdrPhoneHref(true)); // by this it is known that the dashboard is behind it
    webSdrArrange();
    webSdr.view.box.querySelector(webSdr.view.home).focus({ preventScroll: true });
  });
  webSdrPhone.link = link;
  document.querySelector("main.layout").before(link);
  window.addEventListener("popstate", () => {
    webSdrPhone.leaving = false;
    webSdrArrange();
  });
}

// Whether a click on a link is the page's to act on. One that asks for a new tab is the browser's.
function webSdrPlainClick(event) {
  if (event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return false;
  event.preventDefault();
  return true;
}

// Takes the page out of the address: by going back to where it was opened, or there is a Back too many.
function webSdrPhoneLeave() {
  if (webSdrPhone.leaving) return; // twice would leave the dashboard
  if (history.state?.webSdr) {
    webSdrPhone.leaving = true;
    history.back(); // popstate
  } else {
    history.replaceState(null, "", webSdrPhoneHref(false));
    webSdrArrange();
  }
}

// Builds the page or takes it away, for webSdrArrange. The view that goes has been let go of.
function webSdrPhoneArrange() {
  const { shows, listen } = webSdr;
  const { link, top } = webSdrPhone;
  const open = shows === "page";
  const was = document.querySelector(".web-sdr-page");
  document.documentElement.classList.toggle("web-sdr-open", open);
  link.hidden = shows !== "";
  link.href = webSdrPhoneHref(true);
  if (open) {
    webSdrPhoneBuild();
    listen.turn(1); // a phone's own buttons are its volume
    scrollTo(0, 0);
  } else if (was) {
    webSdr.view = webSdr.docked;
    was.remove();
    listen.turn(webSdr.volume);
    listen.squelchTo(null); // set by hand it is for as long as the page is open
    scrollTo(0, top);
    if (!link.hidden) link.focus({ preventScroll: true });
  }
}

function webSdrPhoneBuild() {
  const back = webSdrEl("a", "page-back", "← Dashboard");
  back.href = webSdrPhoneHref(false);
  back.addEventListener("click", (event) => {
    if (webSdrPlainClick(event)) webSdrPhoneLeave();
  });
  const { fall, ...waterfall } = webSdrFall(true);
  const scale = webSdrEl("div", "web-sdr-down");
  scale.setAttribute("aria-hidden", "true"); // the list has all that is on it
  const books = webSdrBooks();
  books.setAttribute("aria-orientation", "vertical");
  const headings = ["Repeaters", "Bookmarks"].map((text) => webSdrEl("h3", "", text));
  for (const heading of headings) heading.hidden = true; // until there is something under it
  const [pick, moved] = webSdrRadioPart();
  const page = webSdrEl("main", "web-sdr-page",
    webSdrEl("div", "web-sdr-top", back, webSdrEl("h2"), pick, webSdrEl("span", "web-sdr-band")),
    fall, scale,
    webSdrEl("div", "web-sdr-list", headings[0], webSdrMarks(), headings[1], books, webSdrEl("p", "web-sdr-absent")),
    webSdrEl("div", "web-sdr-foot", moved, webSdrSay(), webSdrSoundPart(), ...webSdrOwnPage()));
  webSdr.view = { box: page, ...waterfall, names: webSdrPhonePaint, hint: "Tap a name or the waterfall to listen", home: ".page-back" };
  document.querySelector("main.layout").before(page);
  new ResizeObserver(webSdrFit).observe(fall);
}

// The list and the scale.
function webSdrPhonePaint() {
  const { view: { box }, band } = webSdr;
  const scale = box.querySelector(".web-sdr-down");
  const size = scale.clientHeight;
  if (!band || !size) return;
  const [repeaters, books] = [box.querySelector(".web-sdr-marks"), box.querySelector(".web-sdr-books")];
  const { here } = webSdrPaintMarks(repeaters);
  const { here: bookmarks } = webSdrPaintBooks(books);
  repeaters.hidden = !here.length;
  for (const list of [repeaters, books]) list.previousElementSibling.hidden = list.hidden;

  const at = (frequency) => webSdrPlace(band, frequency) * size;
  const put = (className, top, text = "") => {
    const one = webSdrEl("span", className, text);
    one.style.top = `${top}px`;
    return one;
  };
  const places = webSdrSpread(here.map(({ frequency }) => ({ at: at(frequency), width: WEB_SDR_LABEL })), size, 0);
  const room = places.every(({ width }) => width === WEB_SDR_LABEL); // or there are too many to write them all
  const labels = room ? places.map(({ left }, index) => ({ middle: left + WEB_SDR_LABEL / 2, text: webSdrChannel(here[index].frequency) })) : [];
  const ticks = webSdrTicks(band, size, WEB_SDR_LABEL_ROOM).filter(({ frequency }) => labels.every(({ middle }) => Math.abs(middle - at(frequency)) >= WEB_SDR_LABEL));
  scale.replaceChildren(
    ...bookmarks.map(({ frequency }) => put("web-sdr-line", at(frequency))),
    ...ticks.map(({ frequency, text }) => put("web-sdr-number", at(frequency), text)),
    ...here.map(({ frequency }) => put("web-sdr-line ours", at(frequency))),
    ...labels.map(({ middle, text }) => put("web-sdr-number ours", middle, text)),
  );
}

// For webSdrEnd: takes the link and the page away.
function webSdrPhoneEnd() {
  webSdrPhone.link.remove();
  document.querySelector(".web-sdr-page")?.remove();
  document.documentElement.classList.remove("web-sdr-open");
}
