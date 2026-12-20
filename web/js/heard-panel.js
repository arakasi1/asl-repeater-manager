// Fork feature (Last heard scrolls back, arakasi1/sm-elite#205): on a site with node roles Last heard keeps its frame
// (heading, list, Show more) and patches its rows, so the reader's place, focus and anything later added to the
// heading survive a new row. Beside the maps it scrolls inside its panel and asks for older rows near the bottom;
// below them it shows 10 rows and Show more. Rows carry date headings, Via goes while every row came the same way.
//
// Older rows come from the same /api/heard request with a larger limit, so nobody can read more than before: the
// server caps the limit at 500 for everyone (Engine.heard), and a site with many nodes may return fewer.
//
// Fork feature (Hide Last heard, arakasi1/sm-elite#206): beside the maps, Hide folds the panel to a tab on the right
// edge and the left side takes its column. The browser remembers it. Below the maps, or with Display's own Hide, there
// is neither, and a stored choice does nothing there (body.heard-beside, css/heard-panel.css).
//
// Loaded before app.js; uses its state, loadHeard and renderHeard, and network.js's alignWho, only when called.

const HEARD_FIRST = 50; // rows a page asks for first, as before
const HEARD_MOST = 500; // the server's cap on limit
// While someone reads older rows, new ones push none of them out until there are this many.
const HEARD_KEPT = 1000;
const HEARD_SHOWN = 10; // below the maps, until Show more
const HEARD_MORE = 25;
// limit: what the page asks for, kept across loads (reconnect, node choice, Hide kerchunks).
// more: the last answer filled the limit, so older rows may be left; none is asked for before the first answer, since
// the socket's rows can come first. total: rows the last draw had to show. failed: the last load of older rows didn't
// come, so the next waits to be asked for; before: the limit before that load.
const heardPage = { limit: HEARD_FIRST, more: false, loading: false, failed: false, before: HEARD_FIRST, shown: HEARD_SHOWN, total: 0 };
let heardParts = null;
const HEARD_SHUT_KEY = "smelite-heard-shut"; // "yes" while this browser keeps Last heard folded to its tab
let heardTab = null;
// Each row's markup as it was built, so a redraw keeps the elements that haven't changed (and their focus).
const heardBuilt = new WeakMap();

// The limit for loadHeard's request. A site without roles keeps its 50.
function heardAsk() {
  return state.boot?.network ? heardPage.limit : HEARD_FIRST;
}

// What loadHeard got for that limit; count is null when the request failed. older: it was a load of older rows, which
// asked again asks for the same ones.
function heardAnswered(asked, count, older = false) {
  heardPage.loading = false;
  heardPage.failed = older && count === null;
  if (heardPage.failed) heardPage.limit = heardPage.before;
  if (count !== null) heardPage.more = count >= asked && asked < HEARD_MOST;
}

// The finished rows onHeard keeps. A site without roles keeps its 100.
function heardTrim(rows) {
  if (!state.boot?.network) return rows.slice(0, 100);
  const keep = heardReading() ? HEARD_KEPT : Math.max(heardPage.limit, heardPage.shown);
  // A row pushed out is in the log still, so asking again gets it back.
  if (rows.length > keep && heardPage.limit < HEARD_MOST) heardPage.more = true;
  return rows.slice(0, keep);
}

function heardShown() {
  return heardPage.shown;
}

function heardReading() {
  return Boolean(heardParts && heardFits() && heardParts.box.scrollTop > 0);
}

// A row's key for patching, and its When as a time alone: the date is in the heading above it.
function heardKeyed(row, entry) {
  if (entry.live) {
    row.dataset.key = `live:${entry.node}:${entry.source}:${entry.started}`;
    return;
  }
  row.dataset.key = `id:${entry.id}`;
  row.dataset.started = entry.started;
  row.cells[0].replaceChildren(new Date(entry.started * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }));
}

function heardFrame(host) {
  if (heardParts?.box.parentElement === host) return heardParts;
  const top = document.createElement("header");
  top.className = "heard-head";
  const title = document.createElement("h2");
  title.textContent = "Last heard";
  const hide = document.createElement("button");
  hide.type = "button";
  hide.className = "ghost heard-hide";
  hide.textContent = "Hide";
  hide.setAttribute("aria-label", "Hide Last heard");
  hide.addEventListener("click", () => heardFold(true));
  top.append(title, heardFilterControl(), hide); // Fork feature (Last heard filter, arakasi1/sm-elite#267): js/heard-filter.js
  const box = document.createElement("div");
  box.className = "heard-scroll";
  const table = document.createElement("table");
  table.className = "heard";
  const head = document.createElement("thead");
  const live = document.createElement("tbody");
  live.className = "heard-live";
  const body = document.createElement("tbody");
  table.append(head, live, body);
  const empty = document.createElement("div");
  const end = document.createElement("p");
  end.className = "muted small heard-end";
  end.tabIndex = -1; // the keyboard's place while Try again hides
  end.hidden = true;
  const again = document.createElement("button");
  again.type = "button";
  again.className = "ghost tiny";
  again.textContent = "Try again";
  again.addEventListener("click", () => {
    end.focus();
    heardMore(true);
  });
  end.append(document.createElement("span"), " ", again);
  box.append(table, empty, end);
  const more = document.createElement("button");
  more.type = "button";
  more.className = "ghost heard-more";
  more.textContent = "Show more";
  more.hidden = true;
  more.addEventListener("click", () => {
    heardPage.shown += HEARD_MORE;
    if (heardPage.shown > heardPage.total) heardMore(true);
    renderHeard();
  });
  box.addEventListener("scroll", heardNear, { passive: true });
  host.replaceChildren(top, box, more);
  heardParts = { top, title, hide, box, table, head, live, body, empty, end, more };
  return heardParts;
}

// Put renderHeard's table (or its "nobody yet" note) into the frame. total: the rows there were to show.
function heardShow(host, content, total) {
  const parts = heardFrame(host);
  const mark = heardMark(parts);
  heardFilterPaint(parts.title); // Fork feature (Last heard filter): js/heard-filter.js
  document.body.classList.toggle("heard-fit", heardFits()); // css/drawer.css sizes the column for the list
  heardPage.total = total;
  const listed = content.tagName === "TABLE";
  parts.table.hidden = !listed;
  parts.empty.hidden = listed;
  if (!listed) {
    parts.empty.replaceChildren(content);
  } else {
    const rows = [...content.tBodies[0].rows];
    const live = rows.filter((row) => row.dataset.key.startsWith("live:"));
    // Via says nothing while every row says the same.
    const same = new Set(rows.map((row) => row.cells[2]?.textContent)).size === 1;
    parts.table.classList.toggle("no-via", same);
    const [head] = content.tHead.rows;
    head.dataset.key = "head";
    const columns = head.cells.length - (same ? 1 : 0);
    heardPatch(parts.head, [head]);
    heardPatch(parts.live, live);
    heardPatch(parts.body, heardDays(rows.filter((row) => !live.includes(row)), columns));
    alignWho(parts.table); // Fork feature (name columns): js/network.js
    heardStick(parts);
    heardRestore(parts, mark);
  }
  heardTalking(listed && parts.live.rows.length > 0);
  heardFoot();
  heardNear();
  heardRoom();
}

// A heading before the first row of each day but today.
function heardDays(rows, columns) {
  const out = [];
  let day = new Date().toDateString();
  for (const row of rows) {
    const date = new Date(Number(row.dataset.started) * 1000);
    if (date.toDateString() !== day) {
      day = date.toDateString();
      const heading = document.createElement("tr");
      heading.className = "heard-day";
      heading.dataset.key = `day:${day}`;
      const cell = document.createElement("td");
      cell.colSpan = columns;
      const year = date.getFullYear() === new Date().getFullYear() ? {} : { year: "numeric" };
      cell.textContent = date.toLocaleDateString([], { weekday: "long", month: "long", day: "numeric", ...year });
      heading.append(cell);
      out.push(heading);
    }
    out.push(row);
  }
  return out;
}

// Make a row group hold these rows, in order, keeping each element whose row hasn't changed.
function heardPatch(group, wanted) {
  const keys = new Set(wanted.map((row) => row.dataset.key));
  const old = new Map([...group.rows].map((row) => [row.dataset.key, row]));
  let at = group.firstElementChild;
  const skip = () => {
    while (at && !keys.has(at.dataset.key)) {
      const next = at.nextElementSibling;
      at.remove();
      at = next;
    }
  };
  skip();
  for (const fresh of wanted) {
    const markup = fresh.outerHTML;
    const have = old.get(fresh.dataset.key);
    const row = have && heardBuilt.get(have) === markup ? have : fresh;
    if (row === fresh) heardBuilt.set(fresh, markup);
    if (row === at) {
      at = at.nextElementSibling;
    } else if (have && have === at) {
      at.replaceWith(row);
      at = row.nextElementSibling;
    } else {
      if (have && have !== row) have.remove();
      group.insertBefore(row, at);
    }
    skip();
  }
  while (at) {
    const next = at.nextElementSibling;
    at.remove();
    at = next;
  }
}

// Where the reader is: the first finished row in view under the column headings, and how far down the panel it is.
function heardMark(parts) {
  if (!heardFits() || parts.box.scrollTop <= 0 || parts.table.hidden) return null;
  const under = parts.head.getBoundingClientRect().bottom;
  for (const row of parts.body.rows) {
    const box = row.getBoundingClientRect();
    if (box.bottom > under) return { key: row.dataset.key, top: box.top };
  }
  return null;
}

// Rows added or ended above it don't move it.
function heardRestore(parts, mark) {
  const row = mark && [...parts.body.rows].find((each) => each.dataset.key === mark.key);
  if (row) parts.box.scrollTop += row.getBoundingClientRect().top - mark.top;
}

// Someone talking stays at the top, under the column headings (css/heard-panel.css).
function heardStick(parts) {
  if (!heardFits()) return;
  let top = parts.head.getBoundingClientRect().height;
  for (const row of parts.live.rows) {
    row.style.setProperty("--heard-top", `${top}px`);
    top += row.getBoundingClientRect().height;
  }
}

function heardFoot() {
  if (!heardParts) return;
  const scrolling = heardFits();
  const { loading, failed } = heardPage;
  heardParts.more.hidden = scrolling || heardRows() !== "fit" || (heardPage.shown >= heardPage.total && !heardPage.more);
  const [words, again] = heardParts.end.children;
  words.textContent = loading ? "Loading older rows…" : failed ? "Older rows didn't load." : "No older rows to show.";
  again.hidden = loading || !failed;
  const held = document.activeElement === heardParts.end;
  heardParts.end.hidden = !(loading || failed || (scrolling && !heardPage.more && heardPage.limit > HEARD_FIRST));
  // Try again's place goes once the rows have come: the keyboard goes on to Show more, or to the list.
  if (held && heardParts.end.hidden) {
    if (heardParts.more.hidden) heardParts.box.tabIndex = -1;
    (heardParts.more.hidden ? heardParts.box : heardParts.more).focus({ preventScroll: true });
  }
}

// At the foot of a long page the side column ends above the window's bottom, and the panel pinned to its end, as high as
// the window, would have its heading above the window's top. There it is only as high as the column leaves room for
// (css/drawer.css).
function heardRoom() {
  if (!heardParts) return;
  const panel = heardParts.box.parentElement;
  const look = getComputedStyle(panel);
  const top = look.position === "sticky" ? parseFloat(look.top) || 0 : null;
  const room = top === null ? Infinity : panel.parentElement.getBoundingClientRect().bottom - top;
  if (room < innerHeight - 2 * top) panel.style.setProperty("--heard-room", `${Math.floor(room)}px`);
  else panel.style.removeProperty("--heard-room");
}
addEventListener("scroll", heardRoom, { passive: true });
addEventListener("resize", heardRoom);

// Near the bottom of the scrolling list, or with a list too short to scroll, ask for older rows.
function heardNear() {
  const box = heardParts?.box;
  if (!box || !heardFits() || heardParts.table.hidden) return;
  if (box.scrollHeight - box.scrollTop - box.clientHeight < box.clientHeight) heardMore();
}

// Fork feature (Last heard filter, arakasi1/sm-elite#267): a new filter starts the list again from its first rows, at
// the top (js/heard-filter.js).
function heardRestart() {
  Object.assign(heardPage, { limit: HEARD_FIRST, before: HEARD_FIRST, shown: HEARD_SHOWN, more: false, failed: false });
  if (heardParts) heardParts.box.scrollTop = 0;
}

// again: asked for by a click. After a load that failed, scrolling alone doesn't ask again.
function heardMore(again = false) {
  if (heardPage.loading || !heardPage.more || !state.heardEnabled || !state.selected.length) return;
  if (heardPage.failed && !again) return;
  heardPage.before = heardPage.limit;
  heardPage.limit = Math.min(HEARD_MOST, heardPage.limit * 2);
  heardPage.loading = true;
  heardFoot();
  loadHeard(true);
}

// The tab Last heard folds to, after its panel in the side column. Only on a site with node roles, and not on the
// map-only page, which has no side column (js/netmap-only.js).
function wireHeardHide() {
  if (netmapOnly) return;
  heardTab = document.createElement("button");
  heardTab.type = "button";
  heardTab.className = "heard-tab";
  const mark = document.createElement("span");
  mark.className = "heard-tab-mark";
  heardTab.append(mark, "Last heard");
  heardTab.addEventListener("click", () => heardFold(false));
  $("heard").after(heardTab);
  heardTalking(false);
  document.body.classList.toggle("heard-shut", localStorage.getItem(HEARD_SHUT_KEY) === "yes");
  const beside = () => document.body.classList.toggle("heard-beside", pageColumns()); // js/netmap-cards.js
  beside();
  addEventListener("resize", beside);
}

// Fold or open it, and put focus on what undoes that. The map lays itself out again for the new width (its stage's
// ResizeObserver, js/netmap.js).
function heardFold(shut) {
  if (shut) localStorage.setItem(HEARD_SHUT_KEY, "yes");
  else localStorage.removeItem(HEARD_SHUT_KEY);
  document.body.classList.toggle("heard-shut", shut);
  if (shut) {
    heardTab.focus();
    return;
  }
  renderHeard(); // the rows held at the top were measured while folded
  heardParts?.hide.focus();
}

// The tab's mark while someone is talking, which a screen reader hears in its name.
function heardTalking(talking) {
  if (!heardTab) return;
  heardTab.classList.toggle("talking", talking);
  const name = talking ? "Show Last heard, someone is talking" : "Show Last heard";
  heardTab.setAttribute("aria-label", name);
  heardTab.title = name;
}
