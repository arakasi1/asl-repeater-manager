// Puts the network map in each state and holds the rules to it: what tools/map-check.sh runs in the browser, through
// playwright-cli's run-code, after states.js, message.js, drawing.js and rules.js. Returns { code, lines }, the script's
// exit code and what it prints.
//
// The page talks to the demo through a socket this holds. Once it has the demo's nodes, nothing more of the demo's gets
// through and each state's messages come in its place, so the page draws them as it would the server's, and the demo's
// own script can't change a state while it is read.

const SETTLE_LIMIT = 15_000; // ms: only how long to wait before calling a state broken, never how long it takes

async function checkMap(page, { port, cookie, width, cases, theme, reduced, shots, webSdr }) {
  const context = await page.context().browser().newContext({
    viewport: { width, height: 900 }, reducedMotion: reduced ? "reduce" : "no-preference", colorScheme: "dark",
  });
  try {
    await context.addCookies([{ name: "asl-rm", value: cookie, domain: "127.0.0.1", path: "/" }]);
    const tab = await context.newPage();
    const errors = [];
    tab.on("pageerror", (error) => errors.push(String(error)));
    const socket = { page: null, live: true };
    await tab.routeWebSocket(/\/ws$/, (route) => {
      const server = route.connectToServer();
      socket.page = route;
      server.onMessage((message) => socket.live && route.send(message));
    });
    if (!webSdr) {
      await tab.route("**/api/bootstrap", async (route) => {
        const reply = await route.fetch();
        const { web_sdr: _, ...boot } = await reply.json();
        await route.fulfill({ response: reply, json: boot });
      });
    }
    if (theme) await tab.addInitScript((id) => localStorage.setItem("asl-rm-theme", id), theme);
    const unusable = (why) => ({ code: 2, lines: [`map-check: ${why}`] });
    try {
      await tab.goto(`http://127.0.0.1:${port}/`);
      await tab.waitForFunction(() => typeof state !== "undefined" && state.boot, null, { timeout: SETTLE_LIMIT });
    } catch (error) {
      return unusable(`no dashboard on port ${port}: ${error.message.split("\n")[0]}`);
    }
    const themes = await tab.evaluate((id) => (!id || themeById(id) ? null : [...BUILT_IN_THEMES, ...siteThemes()].map((item) => item.id)), theme);
    if (themes) return unusable(`no theme "${theme}"; there is ${themes.join(", ")}`);
    try {
      await tab.waitForFunction(() => netmapState.data && [...netmapState.maps].some((map) => map.cards && map.shown())
        && state.selected.every((id) => state.nodes.has(id)), null, { timeout: SETTLE_LIMIT });
    } catch {
      return unusable(`the demo on port ${port} has no map with cards: start it with "tools/demo.sh start hub ${port}"`);
    }
    socket.live = false;
    const own = await tab.evaluate(() => {
      document.querySelector(".netmap-stage").scrollIntoView({ block: "start" }); // a map off the screen isn't drawn
      return { nodes: netmapState.data.nodes.filter((node) => node.ours), snapshots: [...state.nodes.values()], map: state.boot.network_map };
    });

    const lines = [];
    let failed = 0;
    let expectedFailures = 0;
    for (const [index, id] of cases.entries()) {
      const { messages, expected } = mapMessage(STATES[id], own, index + 1);
      Object.assign(expected, { reduced });
      const found = new Map(); // by what is wrong, where a box that scrolls was at the first of it
      const look = async (at) => {
        const drawing = await tab.evaluate(readDrawing);
        for (const failure of brokenRules(drawing, expected)) if (!found.has(failure.text)) found.set(failure.text, { ...failure, at });
      };
      const shot = async (suffix = "") => {
        if (shots) await tab.locator(".netmap-stage").screenshot({ path: `${shots}/${width}-${id}${suffix}.png` });
      };
      await tab.evaluate(prepareState, { hide: expected.hide, map: expected.open.length ? "asl" : own.map });
      for (const message of messages) socket.page.send(JSON.stringify(message));
      const problem = await tab.evaluate(settled, { token: index + 1, limit: SETTLE_LIMIT });
      if (problem) found.set(problem, { rule: "set up", text: `set up: ${problem}`, names: "", why: problem, at: null });
      else if (expected.scroll) {
        const stops = await tab.evaluate(scrollStops, expected.scroll);
        for (const top of stops) {
          await tab.evaluate(scrollBox, { key: expected.scroll, top });
          await look(top);
          if (top === stops[0] || top === stops.at(-1) || top === stops[Math.floor(stops.length / 2)]) await shot(`-${top}`);
        }
        if (!stops.length) await look(null);
      } else {
        await look(null);
        await shot();
      }
      for (const error of errors.splice(0)) found.set(error, { rule: "page error", text: `page error: ${error}`, names: "", why: error, at: null });
      for (const { text, at, ...failure } of found.values()) {
        const known = KNOWN.find((item) => isKnown(item, id, width, failure));
        if (known) expectedFailures += 1;
        else failed += 1;
        lines.push(`${known ? "known" : "FAIL "} ${width} px, ${id}${at === null ? "" : `, scrolled ${at}`}: ${text}${known ? ` (known: ${known.why})` : ""}`);
      }
    }
    const known = expectedFailures ? `, ${expectedFailures} known` : "";
    lines.push(`${width} px: ${cases.length} state${cases.length === 1 ? "" : "s"}, ${failed} failure${failed === 1 ? "" : "s"}${known}`);
    return { code: failed ? 1 : 0, lines };
  } finally {
    await context.close();
  }
}

// Whether a failure is just what an entry of KNOWN says, and no worse.
function isKnown({ state: id, rule, lines, says, least = 0, widths: [from, to] }, state, width, failure) {
  const said = failure.why.match(says);
  return id === state && rule === failure.rule && lines === failure.names && width >= from && width <= to && Boolean(said) && Number(said[1] ?? least) >= least;
}

// What breaks each rule in this drawing: { rule, text, names, why }, with the names of the lines in an order of their own, since
// the page's depends on what it drew before.
function brokenRules(drawing, expected) {
  return Object.entries(RULES).flatMap(([rule, check]) => {
    const found = [];
    check(drawing, expected, (why, ...lines) => {
      const names = lines.map((line) => line.name).sort().join(" / ");
      found.push({ rule, names, why, text: `${rule}: ${[names, why].filter(Boolean).join(": ")}` });
    });
    return found;
  });
}

// ---- In the page ----

// Before a state's messages: its filters, by their own buttons, and whether pills keep room for a +N, which they do only
// where the site asks AllStarLink.
function prepareState({ hide, map }) {
  state.boot.network_map = map;
  for (const chip of document.querySelectorAll("#network-map .netmap-chip")) {
    if ((chip.getAttribute("aria-pressed") === "false") !== hide.includes(chip.dataset.kind)) chip.click();
  }
}

// Wait until the page has drawn the message with this token and nothing on the map moves any more. Returns what went
// wrong, or "".
async function settled({ token, limit }) {
  // A join that has just gone is held on the map for some seconds: look again with those over.
  hubPanelsSync();
  hubPanelsSync(Date.now() + HUB_JOIN_GRACE);
  const until = performance.now() + limit;
  const frame = () => new Promise((resolve) => requestAnimationFrame(resolve));
  const stage = document.querySelector("#network-map .netmap-stage");
  const places = () => JSON.stringify([...stage.querySelectorAll(".netmap-svg :is(.link, .plate), .netmap-crowd, .netmap-cards > *")].map((element) => {
    const { x, y, width, height } = element.getBoundingClientRect();
    return [x, y, width, height, element.scrollTop];
  }));
  let was = "";
  let still = 0;
  while (still < 3) {
    if (performance.now() > until) return "the map didn't draw it and come to rest";
    await frame();
    const drawn = [...netmapState.maps].some((map) => map.shown() && map.drawn?.data.token === token);
    const sliding = stage.getAnimations({ subtree: true }).some((animation) => animation instanceof CSSTransition && animation.playState === "running");
    const now = drawn && !sliding ? places() : "";
    still = now && now === was ? still + 1 : 0;
    was = now;
  }
  return "";
}

// How far to scroll a crowded box, from its top to its foot: in small steps, so pills are seen whole, cut and gone.
function scrollStops(key) {
  const crowd = [...netmapState.maps].find((map) => map.shown()).crowds.get(key);
  const most = crowd ? crowd.scrollHeight - crowd.clientHeight : 0;
  const step = Math.max(9, Math.ceil(most / 40));
  return most > 0 ? [...Array.from({ length: Math.ceil(most / step) }, (_, index) => index * step), most] : [];
}

// Scroll it there and wait for the frame in which the page has moved its lines.
async function scrollBox({ key, top }) {
  const crowd = [...netmapState.maps].find((map) => map.shown()).crowds.get(key);
  crowd.scrollTop = top;
  for (let frame = 0; frame < 2; frame += 1) await new Promise((resolve) => requestAnimationFrame(resolve));
}
