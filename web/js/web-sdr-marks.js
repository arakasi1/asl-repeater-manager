// What has a name on the Web SDR's band: the site's repeaters, and its bookmarks, which are quieter (#397, #402). The buttons are the
// same in both views, each at its frequency above the dock's waterfall and in a list on a phone's page (js/web-sdr-phone.js). The
// dock's scale is here too.
//
// Uses js/web-sdr-dock.js's state and helpers and js/network.js's labelBesideFrequency only when called.

const WEB_SDR_GAP = 4; // pixels between two repeaters' names

// The site's nodes that have a place on a Web SDR, for the Admin page's tab too.
function webSdrRepeaters() {
  return webSdrPlaced((state.boot.nodes || []).map(({ id, label, frequency }) => ({ name: labelBesideFrequency(id) || label || id, frequency })));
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

function webSdrMarks() {
  const list = webSdrEl("ul", "web-sdr-marks");
  list.setAttribute("aria-label", "Repeaters in this band");
  return list;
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

// Puts the buttons of the repeaters in the band into their list: `here`, their places, and `marks`, the buttons.
function webSdrPaintMarks(list) {
  const here = webSdr.placed.filter(({ frequency }) => webSdrWithin(webSdr.band, frequency));
  const before = new Map([...list.querySelectorAll(".web-sdr-mark")].map((mark) => [mark.dataset.frequency, mark]));
  // One that was there stays the same element: a click on it may have begun, and the keyboard may be on it.
  const marks = here.map(({ frequency, names }) => before.get(String(frequency)) ?? webSdrMark(frequency, names));
  if (marks.length !== before.size || marks.some((mark) => !mark.parentNode)) list.replaceChildren(...marks.map((mark) => webSdrEl("li", "", mark)));
  return { here, marks };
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

// A bookmark's button: its name, and what shows of it under the mouse or the keyboard.
function webSdrBookmark({ frequency }) {
  const book = webSdrEl("button", "web-sdr-book", webSdrEl("span", "web-sdr-book-name"), webSdrEl("span", "web-sdr-book-all"));
  book.type = "button";
  book.dataset.frequency = frequency;
  book.addEventListener("click", () => {
    if (book.getAttribute("aria-disabled") !== "true") webSdr.listen.tune(frequency, webSdrModeAt(frequency));
  });
  return book;
}

// Puts the site's bookmarks that are in the band in there, each with its words: `here`, the bookmarks, and `books`, their buttons.
function webSdrPaintBooks(row) {
  const { band, bookmarks, when: { link } } = webSdr;
  webSdr.playable = bookmarks.filter(({ mode }) => webSdrHasMode(link, mode));
  const here = bookmarks.filter(({ frequency }) => webSdrWithin(band, frequency));
  row.hidden = !here.length;
  const before = new Map([...row.children].map((book) => [book.dataset.frequency, book]));
  const books = here.map((bookmark) => before.get(String(bookmark.frequency)) ?? webSdrBookmark(bookmark)); // as with the repeaters
  if (books.length !== before.size || books.some((book) => !book.parentNode)) row.replaceChildren(...books);
  if (books.length) webSdrStopAt(row, books.find((book) => book.tabIndex === 0) ?? books[0]);
  for (const [index, book] of books.entries()) {
    const { name, frequency, mode: key } = here[index];
    const mode = webSdrModeOf(link, key).name;
    const lacks = webSdr.playable.includes(here[index]) ? "" : webSdrLacks(key, mode);
    const words = [name, webSdrChannel(frequency), mode, lacks && `(${lacks})`].filter(Boolean).join(" ");
    if (book.getAttribute("aria-label") === words) continue;
    book.setAttribute("aria-label", words);
    book.setAttribute("aria-disabled", String(Boolean(lacks)));
    const [short, all] = book.children;
    const label = key === WEB_SDR_FM.key ? "" : mode;
    short.replaceChildren(name, ...(label && [" ", webSdrEl("small", "", label)]));
    // Under the mouse it says what a click gives. In the phone's list it is there all the time, and is a label.
    const given = webSdr.view === webSdr.docked ? mode : label;
    all.replaceChildren(name, " ", webSdrEl("small", "", [webSdrChannel(frequency), given].filter(Boolean).join(" ")), ...(lacks ? [" ", webSdrEl("span", "web-sdr-lacks", lacks)] : []));
  }
  return { here, books };
}

// Which bookmark the keyboard comes to.
function webSdrStopAt(row, stop) {
  for (const book of row.children) book.tabIndex = book === stop ? 0 : -1;
}

function webSdrWalk(event) {
  if (event.ctrlKey || event.altKey || event.metaKey || event.shiftKey) return;
  const books = [...event.currentTarget.children];
  const now = books.indexOf(event.target);
  const down = event.currentTarget.getAttribute("aria-orientation") === "vertical"; // the phone's list
  const next = { ArrowLeft: now - 1, ArrowRight: now + 1, ...(down && { ArrowUp: now - 1, ArrowDown: now + 1 }), Home: 0, End: books.length - 1 }[event.key];
  if (next === undefined) return;
  event.preventDefault();
  books[next]?.focus();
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
  const lines = webSdrSvg("svg", { class: "web-sdr-lines", "aria-hidden": "true" });
  for (const old of scale.querySelectorAll(".web-sdr-lines, .web-sdr-tick")) old.remove();
  scale.prepend(lines, ...ticks);
  if (!list.isConnected) scale.append(list);
  const wanted = marks.map((mark, index) => ({ at: at(here[index].frequency) - WEB_SDR_GAP, width: Math.ceil(mark.getBoundingClientRect().width) }));
  webSdrSpread(wanted, size - 2 * WEB_SDR_GAP, WEB_SDR_GAP).forEach(({ left, width }, index) => {
    const mark = marks[index];
    mark.classList.toggle("cut", width < wanted[index].width); // its name needs the room more than its frequency
    mark.style.left = `${left + WEB_SDR_GAP}px`;
    mark.style.width = `${width}px`;
    const to = at(here[index].frequency);
    const from = Math.max(left + 2 * WEB_SDR_GAP, Math.min(left + width, to)); // from where the name is nearest
    lines.append(webSdrSvg("line", { x1: from, y1: mark.offsetTop + mark.offsetHeight, x2: to, y2: scale.clientHeight }));
  });
  webSdrPaintBookmarks(scale, lines, at);
}

// The quieter row: the bookmarks, each with a short line to its frequency.
function webSdrPaintBookmarks(scale, lines, at) {
  let row = scale.querySelector(".web-sdr-books");
  if (!row) {
    row = webSdrBooks();
    scale.append(row);
  }
  const { here, books } = webSdrPaintBooks(row);
  scale.classList.toggle("booked", here.length > 0);
  if (!books.length) return;
  const size = scale.clientWidth;
  const wide = books.map((book) => [...book.children].map((words) => Math.ceil(words.getBoundingClientRect().width)));
  const places = webSdrRow(here.map(({ frequency }, index) => ({ at: at(frequency), width: wide[index][0] })), size, WEB_SDR_GAP);
  const top = row.offsetTop + row.offsetHeight;
  for (const [index, { left, width, named }] of places.entries()) {
    const [book, to] = [books[index], at(here[index].frequency)];
    book.classList.toggle("tick", !named);
    book.style.left = `${left}px`;
    book.style.width = `${width}px`;
    book.lastChild.style.left = `${Math.max(0, Math.min(size - wide[index][1], left + (width - wide[index][1]) / 2)) - left}px`;
    const from = named ? Math.max(left + WEB_SDR_GAP, Math.min(left + width - WEB_SDR_GAP, to)) : left + width / 2;
    lines.append(webSdrSvg("line", { x1: from, y1: top, x2: to, y2: top + WEB_SDR_GAP, class: "web-sdr-book-line" }));
  }
}

// An element of a drawing, with its attributes.
function webSdrSvg(tag, attributes) {
  const element = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) element.setAttribute(name, value);
  return element;
}
