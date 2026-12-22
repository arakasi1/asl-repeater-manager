// Loads the base's page and the working tree's at one width and compares them: what tools/page-diff.sh runs in the
// browser, through playwright-cli's run-code, after read.js and compare.js. Returns { same, lines }, or { problem }.
//
// The demos follow a script by the clock and their counters go on, so two pages that each talked to their own would never
// be the same. So the working tree's demo is recorded once, and then both pages get that recording: the same answers, the
// same socket messages, on a clock that starts at the same second and moves only when this moves it. Each page keeps its
// own demo's files and startup data, so what a change adds to the server's startup data still shows.

const LIMIT = 60_000; // ms: only how long to wait before giving up, never how long it takes
const SHOWN = 40; // differences printed for a width

async function diffPage(page, { width, base, work }) {
  const browser = page.context().browser();
  const recording = { answers: new Map(), messages: [], at: 0 };
  const load = async (side, look) => {
    const context = await browser.newContext({ viewport: { width, height: 900 }, colorScheme: "dark" });
    try {
      if (side.cookie) await context.addCookies([{ name: "smelite", value: side.cookie, domain: "127.0.0.1", path: "/" }]);
      return await look(await context.newPage());
    } finally {
      await context.close();
    }
  };
  let about = "the working tree";
  try {
    // By the end of a first load the demo has polled every node, and it sends the next page all of it at once.
    await load(work, (tab) => live(tab, work));
    await load(work, (tab) => record(tab, work, recording));
    const after = await load(work, (tab) => replay(tab, work, recording));
    about = "the base";
    const before = await load(base, (tab) => replay(tab, base, recording));
    const lines = [
      ...before.errors.filter((error) => !after.errors.includes(error)).map((error) => `page error only in the base: ${error}`),
      ...after.errors.filter((error) => !before.errors.includes(error)).map((error) => `page error only in the working tree: ${error}`),
      ...differences(before, after),
    ];
    if (!lines.length) return { same: true, lines: [`${width} px: same (${count(after.tree)} elements)`] };
    const more = lines.length > SHOWN ? [`  and ${lines.length - SHOWN} more`] : [];
    return { same: false, lines: [`${width} px: ${lines.length} difference${lines.length === 1 ? "" : "s"}`, ...lines.slice(0, SHOWN).map((line) => `  ${line}`), ...more] };
  } catch (error) {
    return { problem: `${width} px: the page of ${about} didn't load and come to rest: ${error.message}` };
  }
}

function count({ children }) {
  return children.reduce((sum, child) => sum + count(child), 1);
}

// Load a page that talks to its demo, and wait until it has drawn its first snapshot of every node, and its map if it has
// one. A page that asks for a login has neither.
async function live(tab, { port }) {
  await tab.goto(`http://127.0.0.1:${port}/`);
  await tab.waitForFunction(() => {
    if (typeof state === "undefined" || !state.boot) return false;
    if (!state.socket) return true;
    if (!state.selected.every((id) => state.nodes.has(id))) return false;
    const stage = document.querySelector(".netmap-stage");
    stage?.scrollIntoView(); // a map off the screen isn't sent to the page
    return !stage || typeof netmapState === "undefined" || Boolean(netmapState.data);
  }, null, { timeout: LIMIT });
}

// Keep what the working tree's demo answers and sends a page.
async function record(tab, side, recording) {
  const asking = requests(tab);
  let server;
  let recorded;
  await tab.routeWebSocket(/\/ws$/, (route) => {
    server = route.connectToServer();
    server.onMessage((message) => {
      if (JSON.parse(message).type === "pong") recorded();
      else {
        recording.messages.push(message);
        route.send(message);
      }
    });
  });
  await tab.route(/\/api\//, (route) => answer(route, recording));
  await live(tab, side);
  if (server) {
    // The server takes a socket's messages in turn, so its pong comes after all that the page asked for.
    const done = new Promise((resolve) => { recorded = resolve; });
    server.send(JSON.stringify({ action: "ping" }));
    await done;
  }
  await rest(tab, asking);
  recording.at = await tab.evaluate(() => Date.now());
  await tab.unrouteAll({ behavior: "ignoreErrors" }); // this page goes on asking until it closes
}

// The requests a page still waits for, kept up to date.
function requests(tab) {
  const asking = new Set();
  tab.on("request", (request) => asking.add(request));
  for (const over of ["requestfinished", "requestfailed"]) tab.on(over, (request) => asking.delete(request));
  return asking;
}

// Answer a page's request from the recording, or add its own demo's answer if nothing asked for that before.
async function answer(route, { answers }) {
  const request = route.request();
  const { pathname, search } = new URL(request.url());
  const key = `${request.method()} ${pathname}${search}`;
  const own = pathname === "/api/bootstrap";
  if (own || !answers.has(key)) {
    const reply = await route.fetch();
    const kept = { status: reply.status(), contentType: reply.headers()["content-type"], body: await reply.body() };
    if (own && answers.has(key)) {
      // What in the startup data goes by the clock, each demo's own otherwise.
      const [data, first] = [kept, answers.get(key)].map(({ body }) => JSON.parse(body.toString()));
      for (const name of ["today", "login_expires"]) if (name in data && name in first) data[name] = first[name];
      await route.fulfill({ ...kept, body: JSON.stringify(data) });
      return;
    }
    answers.set(key, kept);
  }
  await route.fulfill(answers.get(key));
}

// Load a page on the recording and read it once it has come to rest.
async function replay(tab, { port }, recording) {
  const errors = [];
  const asking = requests(tab);
  tab.on("pageerror", (error) => errors.push(String(error)));
  let socket;
  await tab.routeWebSocket(/\/ws$/, (route) => { socket = route; });
  await tab.route(/\/api\//, (route) => answer(route, recording));
  await tab.clock.install({ time: recording.at });
  await tab.clock.pauseAt(recording.at + 1000);
  await tab.goto(`http://127.0.0.1:${port}/`);
  await tab.waitForFunction(() => typeof state !== "undefined" && state.boot, null, { timeout: LIMIT, polling: 50 });
  await run(tab, asking, 2);
  for (const message of socket ? recording.messages : []) {
    // One at a time: what the map draws depends on what it drew before, so both pages must draw at the same messages.
    socket.send(message);
    await rest(tab, asking);
  }
  await run(tab, asking, 6);
  await tab.evaluate(() => document.querySelector(".netmap-stage")?.scrollIntoView()); // one off the screen isn't drawn
  await run(tab, asking, 4);
  return { ...await tab.evaluate(readPage), errors };
}

// Move the page's clock on by a second at a time, and let it finish what that started before the next.
async function run(tab, asking, steps) {
  for (let step = 0; step < steps; step += 1) {
    await rest(tab, asking);
    await tab.clock.runFor(1000);
  }
  await rest(tab, asking);
}

async function rest(tab, asking) {
  const until = Date.now() + LIMIT;
  let was = "";
  for (let still = 0; still < 3;) {
    if (Date.now() > until) throw new Error(asking.size ? `no answer to ${[...asking].map((request) => request.url()).join(", ")}` : "it never stood still");
    const now = await tab.evaluate(() => new Promise((resolve) => {
      // The page's own frames stand still with its clock; an observer is called in the browser's next real one.
      new ResizeObserver((_, observer) => {
        observer.disconnect();
        resolve(document.documentElement.outerHTML);
      }).observe(document.documentElement);
    }));
    still = now === was && !asking.size ? still + 1 : 0;
    was = now;
  }
}
