// Opens the dashboard of a running hub demo in several windows and holds the Web SDR dock to what it has to do there: what
// tools/web-sdr-check.sh runs in the browser, through playwright-cli's run-code. Returns the script's exit code and what
// it prints. What the dock works out without a page is tested in tests/test_web_sdr_page.py.

async function checkWebSdr(page, { port, shots, user, only }) {
  const site = `http://127.0.0.1:${port}`;
  const browser = page.context().browser();
  const LIMIT = 15_000; // ms: only how long to wait before calling something broken
  const failed = [];
  let count = 0;
  const is = (what, got, want = true) => {
    count += 1;
    if (JSON.stringify(got) !== JSON.stringify(want)) failed.push(`${what}: got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`);
  };

  // A window of its own on the dashboard. `sockets` has each connection to the Web SDR, with what the page sent on it. By the
  // dashboard's clock it is `past` minutes after a full hour there as it opens: at 5 comes the break. `browserClock` is a time
  // for the browser's own clock, which then goes on by `tab.clock.fastForward` too. With `sound`, what it plays can be recorded.
  // `phone` is a phone's browser: its fingers, its pixels and its layout.
  async function open({ width = 1440, height = 900, theme = "dark", path = "/", stored = null, motion = "no-preference", fake = null, before = null, scale = 1, login = true, past = 30, browserClock = null, sound = false, touch = false, phone = false } = {}) {
    // Playwright's Firefox has a phone's fingers and pixels, but not its way to lay a page out.
    const mobile = phone && { hasTouch: true, deviceScaleFactor: 3, ...(browser.browserType().name() !== "firefox" && { isMobile: true }) };
    const context = await browser.newContext({ viewport: { width, height }, reducedMotion: motion, deviceScaleFactor: scale, hasTouch: touch, bypassCSP: sound, ...mobile });
    if (sound) await hears(context);
    if (login) await context.request.post(`${site}/api/login`, { data: { username: user, password: "demo-password" } });
    await context.addInitScript(([id, choice]) => {
      localStorage.setItem("asl-rm-theme", id);
      if (choice && !localStorage.getItem("asl-rm-web-sdr-dock")) localStorage.setItem("asl-rm-web-sdr-dock", JSON.stringify(choice));
    }, [theme, stored]);
    // What a page learns the dashboard's clock from. It goes on with the browser's, hours that pass in a moment included.
    await context.addInitScript((ahead) => {
      const { get } = Headers.prototype;
      Headers.prototype.get = function shifted(name) {
        const value = get.call(this, name);
        return value && name === "Date" ? new Date(Date.now() + ahead).toUTCString() : value;
      };
    }, past * 60_000 - ((browserClock ? Date.parse(browserClock) : Date.now()) % 3_600_000));
    if (browserClock) await context.clock.install({ time: new Date(browserClock) });
    const tab = await context.newPage();
    tab.setDefaultTimeout(LIMIT);
    tab.sockets = [];
    tab.trouble = [];
    // WebKit calls a request of the dashboard's that a reload here cut off an error, and, with a clock that is made up or on a
    // busy computer, a change of size that it tells of a frame later.
    const cut = /\/api\/.* due to access control checks\.$|^ResizeObserver loop completed/;
    tab.on("console", (message) => { if (message.type() === "error" && !cut.test(message.text())) tab.trouble.push(message.text()); });
    tab.on("pageerror", (error) => { if (!cut.test(error.message)) tab.trouble.push(String(error)); });
    tab.on("websocket", (socket) => {
      if (!socket.url().includes("web-sdr")) return;
      const sent = [];
      socket.on("framesent", ({ payload }) => sent.push(String(payload)));
      tab.sockets.push({ sent, closed: () => socket.isClosed() });
    });
    if (before) await before(tab);
    if (fake) await tab.routeWebSocket(/web-sdr/, fake);
    await tab.goto(site + path);
    await tab.waitForFunction(() => typeof state === "object" && state.boot?.title);
    return tab;
  }
  // A button on the made-up Web SDR's own page. It changes the Web SDR for every window here.
  const press = async (action) => {
    const reply = await page.context().request.post(`${site}/demo-web-sdr/${action}`);
    if (!reply.ok()) throw new Error(`the Web SDR's "${action}" answered ${reply.status()}`);
  };
  // For `before`: these are the site's bookmarks.
  const given = (all) => (tab) => tab.route("**/api/bootstrap", async (route) => {
    const reply = await route.fetch();
    const boot = await reply.json();
    boot.web_sdr.bookmarks = all.map(([megahertz, name, mode = "nfm"]) => ({ name, frequency: Math.round(megahertz * 1e6), mode }));
    await route.fulfill({ response: reply, json: boot });
  });
  const says = (tab, words) => tab.waitForFunction((text) => document.querySelector(".web-sdr-say span")?.textContent === text, words);
  const closed = (tab, index) => until(() => tab.sockets[index].closed());
  // Connected, for the `count`th time.
  const watching = async (tab, count) => {
    await until(() => tab.sockets.length >= count);
    await tab.waitForFunction(() => webSdr.when.state === "watching");
    await says(tab, "");
    is("connections so far", tab.sockets.length, count);
  };
  const done = async (what, tab) => {
    is(`${what}: console`, tab.trouble, []);
    await tab.context().close();
  };
  const until = async (test) => {
    const end = Date.now() + LIMIT;
    while (Date.now() < end) {
      if (await test()) return true;
      await new Promise((next) => { setTimeout(next, 20); });
    }
    return false;
  };
  const named = (tab, name) => tab.waitForFunction((text) => document.querySelector(".web-sdr-band")?.innerText.startsWith(text), name);
  const band = async (tab, one = ".web-sdr .web-sdr-band") => (await tab.locator(one).innerText()).replace(/\s+/g, " ");
  // Rows at the top of the picture that aren't empty, as the page's colors say.
  const drawn = (tab, rows) => tab.waitForFunction((least) => {
    const canvas = document.querySelector(".web-sdr canvas");
    return canvas?.height > least && canvas.getContext("2d").getImageData(5, least, 1, 1).data[2] > 30;
  }, rows);
  const box = (tab, selector) => tab.locator(selector).evaluate((element) => {
    const { top, bottom, left, right } = element.getBoundingClientRect();
    return { top, bottom, left, right };
  });
  // Whether the picture is there, and dimmed.
  const dimmed = (tab) => tab.evaluate(() => {
    const canvas = document.querySelector(".web-sdr canvas");
    return [canvas.getContext("2d").getImageData(5, 20, 1, 1).data[2] > 30, Number(getComputedStyle(canvas).opacity) < 0.5];
  });
  // Whether the words and what stands beside them are inside the picture.
  const fits = async (tab, what, width, beside = ".web-sdr-say button") => {
    const [words, other, fall] = [await box(tab, ".web-sdr-say span"), await box(tab, beside), await box(tab, ".web-sdr-fall")];
    is(`${what}: the words fit`, Math.min(words.top, other.top) >= fall.top && Math.max(words.bottom, other.bottom) <= fall.bottom && words.left >= 0 && other.right <= width);
    is(`${what}: no sideways scroll`, await tab.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  };
  // What is heard, for `seconds`, from the page's first AudioContext, which is the dock's unless an alert came before it.
  const heard = async (tab, seconds = 0.3, index = 0) => listenTo((await record(tab, seconds))[index]);
  // The made-up conversation on simplex is this tone, then a fifth of a second of another. Nobody talks for up to 17 seconds.
  const [SIMPLEX, TONE] = [146.52, 800];
  const plays = async (tab) => await until(async () => (await heard(tab)).tones.some((hertz) => Math.abs(hertz - TONE) < 8)) || until(async () => (await heard(tab)).tones.some((hertz) => Math.abs(hertz - TONE) < 8));
  const at = async (tab, megahertz, off = 0) => {
    const { x, y, width } = await tab.locator(".web-sdr-tuner").boundingBox();
    return [x + ((megahertz - 145.7) / 2.4) * width + off, y + 30];
  };
  const mark = (tab, name) => tab.locator(".web-sdr").getByRole("button", { name }); // with the map off its card is a button too
  const now = async (tab) => {
    await tab.waitForFunction(() => !webSdr.frame); // it is painted
    return (await tab.locator(".web-sdr-now > span, .web-sdr-why").allTextContents()).filter(Boolean).join(" ");
  };
  const does = (tab, state) => tab.waitForFunction((wanted) => webSdr.listen.state === wanted && !webSdr.frame, state);
  // What the page sent after the hello. Auto's level in the demo, 10 dB over the noise in FM, is "auto" here.
  const sent = (tab, from = 1) => tab.sockets.at(-1).sent.slice(from).map((text) => JSON.parse(text)).map(({ type, action, params }) => {
    if (Math.abs(params?.squelch_level + 40.8) < 0.5) params.squelch_level = "auto";
    return type === "dspcontrol" ? action ?? params : type;
  });
  // The same once so many have come: what the page has sent reaches the check a moment later.
  const sends = async (tab, count, from) => {
    await until(() => sent(tab).length >= count);
    return sent(tab, from);
  };
  const tunes = (offset) => ["connectionproperties", { squelch_level: "auto", offset_freq: offset, mod: "nfm", low_cut: -4000, high_cut: 4000, secondary_mod: false }, "start"];
  // The same of a phone's page, where the band runs down.
  const reads = (tab, name) => tab.waitForFunction((text) => document.querySelector(".web-sdr-page .web-sdr-band")?.innerText.startsWith(text), name);
  const saysDown = (tab, words) => tab.waitForFunction((text) => document.querySelector(".web-sdr-page .web-sdr-say span")?.textContent === text && !webSdr.frame, words);
  const drawnDown = (tab, lines) => tab.waitForFunction((least) => {
    const canvas = document.querySelector(".web-sdr-page canvas");
    return canvas?.width > least && canvas.getContext("2d").getImageData(least, 5, 1, 1).data[2] > 30;
  }, lines);
  const nowDown = async (tab) => {
    await tab.waitForFunction(() => !webSdr.frame);
    return (await tab.locator(".web-sdr-page :is(.web-sdr-now > span, .web-sdr-why)").allTextContents()).filter(Boolean).join(" ");
  };
  const listed = (tab) => tab.locator(".web-sdr-page :is(.web-sdr-mark, .web-sdr-book, .web-sdr-absent):visible").evaluateAll((all) => all.map((one) => one.innerText.replace(/\s+/g, " ").trim()));
  const down = async (tab, megahertz) => {
    const { x, y, width, height } = await tab.locator(".web-sdr-page .web-sdr-tuner").boundingBox();
    return [x + width / 2, y + ((megahertz - 145.7) / 2.4) * height];
  };
  // The page is as large as the window, a finger finds everything on it, and nothing is on anything else.
  const tidyPage = async (tab, what, width, height) => {
    await tab.waitForFunction(() => !webSdr.frame);
    const found = await tab.evaluate(() => {
      const view = document.querySelector(".web-sdr-page");
      const all = [...view.querySelectorAll("button, select, a, input")].filter((one) => one.checkVisibility() && !one.closest(".web-sdr-list")).map((one) => [one, one.getBoundingClientRect()]);
      const rows = [...view.querySelectorAll(".web-sdr-list button")].map((one) => one.getBoundingClientRect());
      const cells = [".web-sdr-top", ".web-sdr-fall", ".web-sdr-down", ".web-sdr-list", ".web-sdr-foot"].map((one) => view.querySelector(one).getBoundingClientRect());
      const apart = (boxes) => boxes.every((a, index) => boxes.slice(index + 1).every((b) => a.right <= b.left + 0.5 || b.right <= a.left + 0.5 || a.bottom <= b.top + 0.5 || b.bottom <= a.top + 0.5));
      return {
        page: [document.documentElement.scrollWidth, document.documentElement.scrollHeight, Math.round(view.getBoundingClientRect().height)],
        small: all.filter(([, one]) => Math.min(one.width, one.height) < 43.9).map(([one]) => one.outerHTML.slice(0, 60)),
        out: all.filter(([, one]) => one.left < 0 || one.right > innerWidth || one.top < 0 || one.bottom > innerHeight).map(([one]) => one.outerHTML.slice(0, 60)),
        apart: [apart(all.map(([, one]) => one)), apart(cells), apart(rows)],
        rows: rows.every((one) => one.height >= 43.9),
        fall: cells[1].width >= 100 && cells[1].height >= 190,
        others: ["header.top", "main.layout", "footer.legend", ".web-sdr", ".web-sdr-link"].filter((one) => document.querySelector(one).checkVisibility()),
      };
    });
    is(`${what}: it fits`, found, { page: [width, height, height], small: [], out: [], apart: [true, true, true], rows: true, fall: true, others: [] });
  };
  const showing = (tab) => tab.evaluate(() => [...document.querySelectorAll(".web-sdr, .web-sdr-tab")]
    .filter((element) => element.checkVisibility({ visibilityProperty: true })).map((element) => (element.matches("button") ? "web-sdr-tab" : "web-sdr")));

  // Who talks on a digital frequency, as a real one says it.
  const PAT = { protocol: "DMR", slot: "0", source: "1999001", sync: "voice", talkeralias: "N0APP Pat", target: "64999", type: "group" };
  const LONG = { ...PAT, slot: "1", source: "1999002", talkeralias: "N0XKD <b>Robin</b><img src=x>" };
  const lines = (tab) => tab.locator(".web-sdr-call").evaluateAll((all) => all.map((line) => line.textContent.replace(/\s+/g, " ").trim()));
  // The made-up Web SDR with words put in its mouth: `shows` has it say these until so many calls show, and then over and over,
  // since without sound, which nobody makes here, a call is over after 5 seconds without a word of it.
  const talks = () => {
    let [socket, on] = [null, []];
    const send = (type, value) => socket.send(JSON.stringify({ type, value }));
    const say = (value) => send("metadata", value);
    const again = setInterval(() => {
      try { on.forEach(say); } catch { clearInterval(again); } // the part gave up, and its window is gone
    }, 1000);
    return {
      send,
      say,
      fake: (one) => {
        socket = one;
        one.connectToServer();
      },
      // What comes right after tuning can be another frequency's, so it isn't taken.
      shows: async (tab, count, ...values) => {
        on = values.filter(({ source }) => source);
        return until(async () => {
          values.forEach(say);
          return (await lines(tab)).length === count;
        });
      },
      hush: () => { on = []; },
      end: () => clearInterval(again),
    };
  };
  // Where everything in the dock or the page is, except the calls themselves.
  const places = (tab, view) => tab.evaluate((root) => [...document.querySelectorAll(`${root}, ${root} *`)]
    .filter((one) => one.getClientRects().length && !one.closest(".web-sdr-calls-now > *, .visually-hidden, option, .web-sdr-meter, svg"))
    .map((one) => { const { x, y, width, height } = one.getBoundingClientRect(); return [one.className || one.tagName, x, y, width, height].join(" "); }), view);

  const parts = {
    // It opens by itself, and shows what is there.
    async opens() {
      for (const theme of ["dark", "light"]) {
        const tab = await open({ theme });
        await named(tab, "VHF 2 m");
        await drawn(tab, 60);
        is("range", await band(tab), "VHF 2 m 145.7–148.1 MHz");
        is("out of the band", await tab.locator(".web-sdr-absent").innerText(), "Not in this band: Mesa Peak");
        is("marks", await tab.locator(".web-sdr-mark").evaluateAll((marks) => marks.map((mark) => mark.innerText.replace(/\s+/g, " "))), ["Valley 146.940", "Ridge Hill 147.300"]);
        // A carrier that is always there, at 147.660: a column brighter than those around it, and where the scale has it.
        is("a signal is under its frequency", await tab.evaluate(() => {
          const canvas = document.querySelector(".web-sdr canvas");
          const at = ((147.66 - 145.7) / 2.4) * canvas.width;
          const light = (x) => canvas.getContext("2d").getImageData(Math.round(x), 20, 1, 1).data[1];
          const most = Math.max(...[-2, -1, 0, 1, 2].map((off) => light(at + off)));
          return most > light(at - 12) + 20 && most > light(at + 12) + 20;
        }));
        is("one connection, and all it sent is the hello", tab.sockets.map(({ sent }) => sent), [["SERVER DE CLIENT client=asl-repeater-manager type=receiver"]]);
        if (shots) await tab.screenshot({ path: `${shots}/dock-${theme}.png` });
        await done(`opens, ${theme}`, tab);
      }
    },

    // Hidden and height: kept by the browser, and hidden is disconnected.
    async remembers() {
      const tab = await open();
      await named(tab, "VHF");
      await tab.getByRole("button", { name: "Hide" }).and(tab.locator(".web-sdr-hide")).click();
      is("hiding closes the connection", await until(() => tab.sockets[0].closed()));
      is("only the tab shows", await showing(tab), ["web-sdr-tab"]);
      is("the keyboard is on the tab", await tab.evaluate(() => document.activeElement.textContent), "▴ Web SDR");
      if (shots) await tab.screenshot({ path: `${shots}/hidden.png` });
      await tab.reload();
      await tab.locator(".web-sdr-tab").waitFor();
      is("still hidden after a reload, without a connection", [await showing(tab), tab.sockets.length], [["web-sdr-tab"], 1]);
      await tab.keyboard.press("Tab");
      await tab.locator(".web-sdr-tab").press("Enter");
      await drawn(tab, 5);
      is("shown, it connects again", tab.sockets.length, 2);
      is("the keyboard is on Hide", await tab.evaluate(() => document.activeElement.textContent), "Hide");
      const before = await box(tab, ".web-sdr");
      await tab.locator(".web-sdr-taller").click();
      const after = await box(tab, ".web-sdr");
      is("about 245 px, or just over half the window", [before.bottom - before.top, after.bottom - after.top].map(Math.round), [245, 495]);
      await drawn(tab, 5);
      if (shots) await tab.screenshot({ path: `${shots}/taller.png` });
      await tab.reload();
      await named(tab, "VHF");
      const later = await box(tab, ".web-sdr");
      is("still taller after a reload", Math.round(later.bottom - later.top), 495);
      await done("remembers", tab);

      const still = await open({ motion: "reduce" });
      await still.locator(".web-sdr-tab").waitFor();
      is("less motion: hidden and not connected", [await showing(still), still.sockets.length], [["web-sdr-tab"], 0]);
      await still.locator(".web-sdr-tab").click();
      await named(still, "VHF");
      await still.reload();
      await named(still, "VHF");
      await done("less motion, shown by choice", still);
    },

    // Nothing of the page is left under it, whatever the window's size.
    async room(sizes = [[1440, 900], [1440, 1200], [1440, 620]]) {
      for (const [width, height] of sizes) {
        for (const stored of [{ hidden: false, tall: false }, { hidden: false, tall: true }, { hidden: true, tall: false }]) {
          const what = `${width}x${height}${stored.hidden ? " hidden" : stored.tall ? " taller" : ""}`;
          const tab = await open({ width, height, stored });
          const mine = stored.hidden ? ".web-sdr-tab" : ".web-sdr";
          if (!stored.hidden) await named(tab, "VHF");
          await tab.waitForFunction(() => document.querySelector("footer.legend").offsetHeight && state.nodes.size);
          is(`${what}: no sideways scroll`, await tab.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
          const dock = await box(tab, mine);
          is(`${what}: at the bottom`, Math.round(dock.bottom), height);
          // Last heard keeps itself in view while the page scrolls, so it has to end above the dock.
          const heard = await tab.evaluate(() => {
            const panel = document.querySelector("#heard");
            scrollTo(0, 200);
            return getComputedStyle(panel).position === "sticky" && panel.getBoundingClientRect().height;
          });
          if (heard !== false && !stored.hidden) is(`${what}: Last heard fits above`, heard <= dock.top, true);
          // In the page's own measure, at one moment: the demo's traffic makes it longer and shorter all the time.
          const below = await tab.evaluate(() => {
            const room = document.documentElement.scrollHeight - scrollY - document.querySelector("footer.legend").getBoundingClientRect().bottom;
            scrollTo(0, document.documentElement.scrollHeight); // for the picture
            return room;
          });
          is(`${what}: the page's end is above it`, below >= height - dock.top - 0.5, true);
          if (!stored.hidden) {
            await tab.evaluate(() => toast("A toast"));
            is(`${what}: toasts are above it`, (await box(tab, ".toast")).bottom <= dock.top, true);
            const marks = await tab.locator(".web-sdr-mark").evaluateAll((all) => all.map((mark) => mark.getBoundingClientRect()).map(({ left, right }) => [left, right]));
            is(`${what}: no name is cut off or touches another`, marks.every(([left, right], index) => left >= 0 && right <= width && (!index || left > marks[index - 1][1])));
          }
          if (shots) await tab.screenshot({ path: `${shots}/end-${what.replace(" ", "-")}.png` });
          await done(what, tab);
        }
      }
    },

    small: () => parts.room([[1024, 700], [820, 1180], [641, 481]]),

    // Where there is none, and so no connection.
    async absent() {
      for (const [what, options] of [["phone", { width: 390, height: 844 }], ["small phone", { width: 360, height: 740 }], ["phone, sideways", { width: 844, height: 390 }],
        ["Admin", { path: "/?view=admin" }], ["History", { path: "/?view=history" }], ["the pop-out map", { path: "/?view=map" }]]) {
        const tab = await open(options);
        await tab.waitForLoadState("networkidle").catch(() => {}); // the dashboard's own socket doesn't count
        is(`${what}: a link to its page on a phone alone`, await tab.locator(".web-sdr-link:visible").count(), what.includes("phone") ? 1 : 0);
        is(`${what}: nothing`, [await showing(tab), tab.sockets.length, await tab.evaluate(() => getComputedStyle(document.body).paddingBottom)], [[], 0, "0px"]);
        is(`${what}: no sideways scroll`, await tab.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
        await done(what, tab);
      }
      const tab = await open();
      await named(tab, "VHF");
      await tab.locator("#stats-btn").click();
      is("not on Stats", await showing(tab), []);
      await tab.keyboard.press("Escape");
      is("back after Stats, on the same connection", [await showing(tab), tab.sockets.length], [["web-sdr"], 1]);
      await tab.setViewportSize({ width: 640, height: 900 });
      is("made as small as a phone's, it lets go", await until(() => tab.sockets[0].closed()));
      is("and nothing shows", await showing(tab), []);
      await tab.setViewportSize({ width: 1440, height: 900 });
      is("and it is back in a larger one", await until(() => tab.sockets.length === 2));
      await drawn(tab, 5);
      await done("resized", tab);
    },

    // Another viewer changes the band for everyone, as the page never does.
    async band() {
      const tab = await open();
      const other = await open({ stored: { hidden: true } });
      await named(tab, "VHF 2 m");
      await drawn(tab, 20);
      const change = (profile) => other.evaluate((id) => new Promise((resolve) => {
        const socket = new WebSocket(webSdrAddress(state.boot.web_sdr.url, location.href));
        socket.onopen = () => socket.send("SERVER DE CLIENT client=check type=receiver");
        socket.onmessage = ({ data }) => {
          if (typeof data !== "string" || !data.includes('"profiles"')) return;
          socket.send(JSON.stringify({ type: "selectprofile", params: { profile: id } }));
          socket.addEventListener("message", (event) => {
            if (!String(event.data).includes('"center_freq"')) return;
            socket.close();
            resolve();
          });
        };
      }), profile);
      await change("vhf|70cm");
      await named(tab, "VHF 70 cm");
      is("the range follows", await band(tab), "VHF 70 cm 442.976–445.024 MHz");
      is("the marks follow", [await tab.locator(".web-sdr-mark").count(), await tab.locator(".web-sdr-absent").innerText()], [0, "Not in this band: Valley, Ridge Hill, Mesa Peak"]);
      await drawn(tab, 5);
      if (shots) await tab.screenshot({ path: `${shots}/other-band.png` });
      await new Promise((next) => { setTimeout(next, 1100); }); // the demo takes one change a second
      await change("vhf|2m");
      await named(tab, "VHF 2 m");
      is("and back", await tab.locator(".web-sdr-mark").count(), 2);
      is("on the one connection", tab.sockets.length, 1);
      await done("band, the other viewer", other);
      await done("band", tab);
    },

    // Connections that end, or never should have been.
    async ends() {
      const [asked, heard, closed] = [[], [], []];
      const old = await open({ fake: (socket) => {
        asked.push(socket.url());
        socket.onMessage((text) => { heard.push(text); socket.send("CLIENT DE SERVER server=openwebrx version=v1.1.0"); });
        socket.onClose(() => closed.push(true));
      } });
      is("older than 1.2.0: it hangs up after the greeting", await until(() => closed.length > 0));
      is("older than 1.2.0: it sent its hello and no more", [asked.length, heard.length], [1, 1]);
      await done("older than 1.2.0", old);

      const routes = [];
      const tab = await open({ fake: (socket) => { routes.push(socket); socket.connectToServer(); } });
      await named(tab, "VHF");
      await drawn(tab, 20);
      await routes[0].close();
      const last = () => tab.evaluate(() => document.querySelector(".web-sdr canvas").toDataURL());
      await tab.waitForTimeout(500);
      const picture = await last();
      await tab.waitForTimeout(4000); // long enough for a quick loop to show
      is("lost: it doesn't connect again", routes.length, 1);
      is("lost: the last picture stays", (await last()) === picture);
      await tab.locator(".web-sdr-hide").click();
      await tab.locator(".web-sdr-tab").click();
      is("lost: shown again, it connects", await until(() => routes.length === 2));
      await drawn(tab, 5);
      await done("lost", tab);
    },

    // What it says when there is nothing to show, and Try now. When it tries by itself is tested without a browser.
    async states() {
      const greeting = "CLIENT DE SERVER server=openwebrx version=v1.2.135";
      const refuse = (reason) => (socket) => socket.onMessage(() => {
        socket.send(greeting);
        socket.send(JSON.stringify({ type: "backoff", reason }));
        socket.close();
      });
      const cases = [
        ["full", refuse("Too many clients"), "The Web SDR is full."],
        ["banned", refuse("Client address banned"), "The Web SDR isn't accepting connections from your address right now."],
        ["no radio", (socket) => socket.onMessage(() => {
          socket.send(greeting);
          socket.send(JSON.stringify({ type: "sdr_error", value: "No SDR Devices available" }));
        }), "The Web SDR has no radio available right now."],
        ["unreachable", (socket) => socket.close(), "The Web SDR can't be reached."],
      ];
      for (const [what, fake, words] of cases) {
        for (const [theme, width] of [["dark", 1440], ["light", 700]]) {
          let works = false;
          let asked = 0;
          const tab = await open({ theme, width, fake: (socket) => {
            asked += 1;
            if (works) socket.connectToServer();
            else fake(socket);
          } });
          await says(tab, words);
          is(`${what}: one connection so far`, asked, 1);
          const [say, again, fall] = [await box(tab, ".web-sdr-say span"), await box(tab, ".web-sdr-say button"), await box(tab, ".web-sdr-fall")];
          is(`${what}, ${width}: the words fit`, Math.min(say.top, again.top) >= fall.top && Math.max(say.bottom, again.bottom) <= fall.bottom && say.left >= 0 && again.right <= width);
          is(`${what}, ${width}: no sideways scroll`, await tab.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
          const setup = tab.getByRole("link", { name: "Check the setup" });
          is(`${what}, ${width}: Check the setup`, await setup.isVisible(), what === "unreachable");
          if (what === "unreachable") is(`${what}, ${width}: and it fits`, [(await box(tab, ".web-sdr-say a")).right <= width, (await box(tab, ".web-sdr-say a")).bottom <= fall.bottom], [true, true]);
          if (shots) await tab.screenshot({ path: `${shots}/says-${what.replace(" ", "-")}-${theme}.png` });
          works = true;
          await tab.getByRole("button", { name: "Try now" }).press("Enter");
          await drawn(tab, 5);
          is(`${what}: Try now brings the picture, on one more connection`, [asked, await tab.locator(".web-sdr-say").innerText()], [2, ""]);
          is(`${what}: the keyboard stays in the dock`, await tab.evaluate(() => document.activeElement.closest(".web-sdr") !== null));
          await done(what, tab);
        }
      }

      // Check the setup is for admins, and opens the tab that has it.
      let asked = 0;
      const unreachable = { fake: (socket) => { asked += 1; socket.close(); } };
      const visitor = await open({ ...unreachable, login: false });
      await says(visitor, "The Web SDR can't be reached.");
      is("Check the setup: not for a visitor", await visitor.getByRole("link", { name: "Check the setup" }).count(), 0);
      await done("unreachable, a visitor", visitor);
      asked = 0;
      const admin = await open(unreachable);
      await says(admin, "The Web SDR can't be reached.");
      await admin.getByRole("link", { name: "Check the setup" }).click();
      await admin.locator("#web-sdr-check button").waitFor();
      is("Check the setup: opens the tab, and nothing runs by itself", [new URL(admin.url()).search, asked], ["?view=admin&tab=web-sdr", 1]);
      await done("unreachable, an admin", admin);
    },

    // The made-up one's own states, as they come over a real connection.
    async pressed() {
      const tab = await open();
      await named(tab, "VHF");
      await drawn(tab, 30);
      try {
        for (const [action, words] of [["full", "The Web SDR is full."], ["ban", "The Web SDR isn't accepting connections from your address right now."]]) {
          await press(action);
          await says(tab, words);
          is(`${action}: the last picture stays, dimmed`, await dimmed(tab), [true, true]);
          is(`${action}: with its band`, await band(tab), "VHF 2 m 145.7–148.1 MHz");
          if (shots) await tab.screenshot({ path: `${shots}/demo-${action}.png` });
          await press("start");
          await tab.getByRole("button", { name: "Try now" }).click();
          await says(tab, "");
          await drawn(tab, 30);
        }
        await press("stop");
        await says(tab, "The Web SDR can't be reached.");
      } finally {
        await press("start");
      }
      await done("the demo's states", tab);
    },

    // However fast somebody clicks, one page's connections are 2 seconds apart, and the first and a click where it is connected
    // wait for nothing.
    async turns() {
      const times = [];
      const tab = await open({ fake: (socket) => {
        times.push(Date.now());
        socket.connectToServer();
      } });
      await drawn(tab, 5);
      const began = Date.now();
      await mark(tab, "Ridge Hill").click();
      await does(tab, "on");
      is("turns: a click where it is connected", [times.length, Date.now() - began < 1500], [1, true]);
      const said = await tab.evaluate(() => {
        for (let turn = 0; turn < 8; turn += 1) for (const one of [".web-sdr-hide", ".web-sdr-tab"]) document.querySelector(one).click();
        document.querySelector(".web-sdr-mark[title^=Ridge]").click();
        return new Promise((next) => { requestAnimationFrame(() => requestAnimationFrame(() => next([".web-sdr-say span", ".web-sdr-now > span"].map((one) => document.querySelector(one).textContent)))); });
      });
      is("turns: a click meanwhile says what it will play", said, ["Connecting…", "Tuning to Ridge Hill 147.300 FM…"]);
      if (shots) await tab.screenshot({ path: `${shots}/turns.png` });
      await does(tab, "on");
      await drawn(tab, 5);
      is("turns: each 2 seconds after the last", [times.length > 1, times.every((time, index) => !index || time - times[index - 1] > 1900)], [true, true]);
      await done("turns", tab);
    },

    // A Web SDR is somebody else's program: what it sends may not hang the page, break it or push things about.
    async nonsense() {
      const long = `<b>Bold</b> ${"W".repeat(5000)}`;
      const config = (value) => JSON.stringify({ type: "config", value });
      const band = (radio, center) => config({ sdr_id: radio, profile_id: "1", center_freq: center, samp_rate: 2_400_000, fft_size: 4096, fft_compression: "adpcm" });
      const profiles = (radios) => JSON.stringify({ type: "profiles", value: radios.map((id) => ({ id: `${id}|1`, name: `${id} ${long}` })) });
      for (const width of [1440, 700]) {
        let socket = null;
        const tab = await open({ width, fake: (one) => {
          socket = one;
          one.onMessage(() => {
            one.send("CLIENT DE SERVER server=openwebrx version=v1.2.135");
            one.send(JSON.stringify({ type: "receiver_details", value: { receiver_name: long } }));
            one.send(band("a", 146_900_000));
            one.send(profiles(["a", "b"]));
          });
        } });
        await named(tab, "a <b>Bold</b> WWW");
        is(`nonsense, ${width}: markup is text`, await tab.locator(".web-sdr-band b b").count(), 0);
        for (const text of ['{"type":"config","value":{"center_freq":1e300}}', '{"type":"config","value":{"fft_size":-9.9999999}}', '{"type":"config","value":{"waterfall_levels":{"min":{"toString":1},"max":{"toString":1}}}}',
          '{"type":"receiver_details","value":{"receiver_name":{"toString":1,"valueOf":1}}}', '{"type":"profiles","value":[null,{"id":{"toString":1},"name":{"toString":1}}]}']) socket.send(text);
        socket.send(Buffer.concat([Buffer.from([1]), Buffer.alloc(200_000)]));
        for (let turn = 0; turn < 3000; turn += 1) {
          socket.send(band(turn % 2 ? "a" : "b", turn % 2 ? 146_900_000 : 448_500_000));
          socket.send(profiles(turn % 2 ? ["a", "b"] : ["b"]));
        }
        socket.send(config({ center_freq: 147_000_000 }));
        await tab.waitForFunction(() => document.querySelector(".web-sdr-band").innerText.includes("145.8–148.2 MHz"));
        socket.send(profiles(["b"]));
        socket.send(band("b", 448_500_000));
        await tab.waitForFunction(() => document.querySelector(".web-sdr-moved").textContent.startsWith("a <b>Bold</b>"));
        const [dock, hide, fall] = [await box(tab, ".web-sdr"), await box(tab, ".web-sdr-hide"), await box(tab, ".web-sdr-fall")];
        is(`nonsense, ${width}: nothing is pushed out`, [hide.right <= width, hide.bottom < fall.top, fall.bottom - fall.top >= 80, Math.round(dock.bottom), dock.top > 450,
          await tab.evaluate(() => document.querySelector(".web-sdr-head").scrollWidth <= innerWidth)], [true, true, true, 900, true, true]);
        if (shots) await tab.screenshot({ path: `${shots}/nonsense-${width}.png` });
        await done(`nonsense, ${width}`, tab);
      }
    },

    // Several radios, each viewer on their own.
    async radios() {
      const tab = await open();
      const other = await open();
      await named(tab, "VHF");
      await named(other, "VHF");
      const pick = tab.getByRole("combobox", { name: "Radio" });
      await pick.waitFor();
      is("radios: their names", await pick.locator("option").allInnerTexts(), ["VHF", "UHF 70 cm"]);
      await pick.selectOption("UHF 70 cm");
      await named(tab, "UHF 70 cm");
      await drawn(tab, 5);
      is("radios: the marks follow", await tab.locator(".web-sdr-mark").evaluateAll((marks) => marks.map((mark) => mark.title)), ["Mesa Peak 448.500"]);
      is("radios: nobody else is moved", [await other.locator(".web-sdr-band b").innerText(), await other.getByRole("combobox", { name: "Radio" }).inputValue()], ["VHF 2 m", "vhf"]);
      is("radios: on the one connection, with one message", [tab.sockets.length, tab.sockets[0].sent.slice(1)], [1, ['{"params":{"sdr":"uhf"},"type":"setsdr"}']]);
      if (shots) await tab.screenshot({ path: `${shots}/radios.png` });
      await tab.reload();
      await named(tab, "UHF 70 cm");
      is("radios: remembered", await pick.inputValue(), "uhf");
      await pick.selectOption("VHF");
      await named(tab, "VHF 2 m");
      await done("radios", other);

      // One that is picked and never comes.
      for (const [theme, width] of [["dark", 1440], ["light", 641]]) {
        const stuck = await open({ theme, width, fake: (one) => {
          const server = one.connectToServer();
          one.onMessage((text) => { if (!String(text).includes("setsdr")) server.send(text); });
        } });
        await named(stuck, "VHF");
        const switched = stuck.getByRole("combobox", { name: "Radio" });
        await switched.selectOption("UHF 70 cm");
        await stuck.locator(".web-sdr-moved:not(:empty)").waitFor();
        is(`radios, ${width}: one that doesn't come`, [await stuck.locator(".web-sdr-moved").innerText(), await switched.inputValue()], ["UHF 70 cm isn't available right now, so you are still on VHF.", "vhf"]);
        const words = await box(stuck, ".web-sdr-moved");
        is(`radios, ${width}: there is room to say that`, [words.right <= width, words.bottom <= (await box(stuck, ".web-sdr-fall")).top], [true, true]);
        if (shots) await stuck.screenshot({ path: `${shots}/missed-${width}.png` });
        await mark(stuck, "Ridge Hill").click();
        await does(stuck, "on");
        await done(`radios, ${width}, one that doesn't come`, stuck);
      }
      try {
        await press("radio");
        await named(tab, "UHF 70 cm");
        const note = tab.locator(".web-sdr-moved");
        is("radios: one failed, and it says so", await note.innerText(), "VHF stopped working, so the Web SDR moved you to UHF 70 cm.");
        is("radios: no switch for one", await pick.isVisible(), false);
        for (const width of [1440, 641]) {
          await tab.setViewportSize({ width, height: 900 });
          const [dock, head, words, fall] = [await box(tab, ".web-sdr"), await box(tab, ".web-sdr-head"), await box(tab, ".web-sdr-moved"), await box(tab, ".web-sdr-fall")];
          is(`radios, ${width}: there is room to say so`, [words.right <= width, head.bottom <= fall.top, fall.bottom - fall.top >= 80, Math.round(dock.bottom)], [true, true, true, 900]);
          if (shots) await tab.screenshot({ path: `${shots}/moved-${width}.png` });
        }
        await press("radio");
        await says(tab, "The Web SDR has no radio available right now.");
        await press("start");
        await says(tab, "");
        await drawn(tab, 5);
        is("radios: they are back, on the same connection", [await pick.isVisible(), await note.isVisible(), tab.sockets.length], [true, false, 2]);
      } finally {
        await press("start");
      }
      await done("radios, one failing", tab);
    },

    // A click plays what is there, Stop ends it, and nothing plays without one. Heard, and not only said.
    async listens() {
      const tab = await open({ sound: true });
      await drawn(tab, 5);
      is("before a click the page hasn't asked for sound", await tab.evaluate(() => window.soundTaps.length), 0);
      is("it says what to do", await now(tab), "Click a repeater or the waterfall to listen");
      const ridge = mark(tab, "Ridge Hill");
      await ridge.press("Enter");
      await does(tab, "on");
      is("a repeater: what it sends", sent(tab), tunes(400_000));
      is("a repeater: what it says", [await now(tab), await ridge.getAttribute("aria-current"), await tab.locator(".web-sdr-play").innerText()], ["🔊 Ridge Hill 147.300 FM", "true", "Stop"]);
      is("a repeater: the keyboard stays on it", await tab.evaluate(() => document.activeElement.title), "Ridge Hill 147.300");
      await tab.mouse.click(...await at(tab, SIMPLEX));
      await does(tab, "on");
      is("the waterfall: what it says", [await now(tab), await ridge.getAttribute("aria-current")], ["🔊 146.520 FM", null]);
      is("the waterfall: the tone that is there comes out", await plays(tab));
      if (shots) await tab.screenshot({ path: `${shots}/listening.png` });
      const play = tab.locator(".web-sdr-play");
      for (const [what, stop] of [["Stop", () => play.press("Enter")], ["the page's own way", () => tab.evaluate(() => webSdrStop())]]) {
        const count = sent(tab).length;
        await stop();
        await tab.waitForTimeout(50);
        is(`${what}: silence at once`, (await heard(tab, 0.5)).loud, 0);
        is(`${what}: it closes the squelch and no more`, sent(tab, 1 + count), [{ squelch_level: 100 }]);
        is(`${what}: the frequency stays`, [await now(tab), await play.innerText()], ["146.520 FM", "Listen"]);
        const picture = () => tab.evaluate(() => document.querySelector(".web-sdr canvas").toDataURL());
        const before = await picture();
        is(`${what}: the waterfall goes on, on the same connection`, [await until(async () => await picture() !== before), tab.sockets.length, tab.sockets[0].closed()], [true, 1, false]);
        await play.press("Enter");
        await does(tab, "on");
        is(`${what}: Listen brings it back`, await plays(tab));
      }
      await tab.reload();
      await drawn(tab, 5);
      is("after a reload nothing plays, and nothing of it is remembered", [await tab.evaluate(() => [window.soundTaps.length, webSdr.listen.state, webSdr.listen.tuned]), sent(tab)], [[0, "off", null], []]);
      await done("listens", tab);
    },

    // The frequency under the mouse, a finger and the keyboard.
    async aims() {
      const tab = await open({ touch: true });
      await drawn(tab, 5);
      const label = tab.locator(".web-sdr-aim span");
      for (const [megahertz, off, wanted] of [[147.3, 0, "Ridge Hill 147.300 FM"], [147.3, 7, "Ridge Hill 147.300 FM"], [147.3, 15, "147.325 FM"], [SIMPLEX, 1, "146.520 FM"], [146.94, -6, "Valley 146.940 FM"], [148.09, 0, "148.090 FM"]]) {
        await tab.mouse.move(...await at(tab, megahertz, off));
        is(`under the mouse at ${megahertz} ${off}`, await label.innerText(), wanted);
        const words = await box(tab, ".web-sdr-aim span");
        is(`and inside the window, at ${megahertz} ${off}`, [words.left >= 0, words.right <= 1440], [true, true]);
      }
      if (shots) await tab.screenshot({ path: `${shots}/aim-end.png` });
      await tab.mouse.move(700, 300);
      is("gone with the mouse", await label.isVisible(), false);
      is("pointing isn't tuning", sent(tab), []);

      const slider = tab.getByRole("slider", { name: "Frequency on the waterfall" });
      await mark(tab, "Ridge Hill").focus();
      await tab.keyboard.press("Tab");
      is("the keyboard comes to the waterfall after the repeaters", await slider.evaluate((element) => element === document.activeElement));
      is("and starts in the middle", await label.innerText(), "146.900 FM");
      for (let step = 0; step < 9; step += 1) await tab.keyboard.press("ArrowRight");
      is("right goes up by 5 kHz", await slider.getAttribute("aria-valuetext"), "146.945 FM");
      await tab.keyboard.press("ArrowLeft");
      is("left goes down", [await slider.getAttribute("aria-valuetext"), await label.innerText()], ["Valley 146.940 FM", "Valley 146.940 FM"]);
      if (shots) await tab.screenshot({ path: `${shots}/aim-keys.png` });
      await tab.keyboard.press("Enter");
      await does(tab, "on");
      is("Enter tunes", [await now(tab), sent(tab)], ["🔊 Valley 146.940 FM", tunes(40_000)]);
      await tab.keyboard.press("ArrowRight");
      is("and pointing elsewhere still isn't tuning", [await label.innerText(), await now(tab)], ["146.945 FM", "🔊 Valley 146.940 FM"]);

      await tab.mouse.move(...await at(tab, 147.0));
      await tab.mouse.down();
      await tab.mouse.move(...await at(tab, 146.2), { steps: 5 });
      is("dragged, it follows", await label.innerText(), "146.200 FM");
      await tab.mouse.up();
      is("and tunes where it is let go", await now(tab), "🔊 146.200 FM");
      await tab.touchscreen.tap(...await at(tab, 147.3, 12));
      is("a finger is less exact", await now(tab), "🔊 Ridge Hill 147.300 FM");
      // A finger that moves makes no click. An automated browser has no way to move one, so these are the events alone.
      const [from, to] = [await at(tab, 146.0), await at(tab, 147.9)];
      const drag = (away) => tab.locator(".web-sdr-tuner").evaluate((element, [[x1, y1], [x2, y2], ends]) => {
        const send = (type, clientX, clientY) => element.dispatchEvent(new PointerEvent(type, { pointerType: "touch", pointerId: 9, isPrimary: true, bubbles: true, clientX, clientY }));
        send("pointerdown", x1, y1);
        for (let step = 1; step <= 4; step += 1) send("pointermove", x1 + ((x2 - x1) * step) / 4, y1);
        const seen = document.querySelector(".web-sdr-aim span").textContent;
        send(ends, x2, y2);
        send("pointerleave", x2, y2);
        return seen;
      }, [from, away ? [to[0], 100] : to, away === "canceled" ? "pointercancel" : "pointerup"]);
      is("dragged up out of the picture, it changes nothing", [await drag("out"), await now(tab)], ["147.900 FM", "🔊 Ridge Hill 147.300 FM"]);
      is("nor when the browser takes the finger for something else", [await drag("canceled"), await now(tab)], ["147.900 FM", "🔊 Ridge Hill 147.300 FM"]);
      is("dragged along it, it tunes where it ends", [await drag(), await now(tab), await label.isVisible()], ["147.900 FM", "🔊 147.900 FM", false]);
      await done("aims", tab);
    },

    // The volume, a browser that stops the sound, and the alerts' chime, which has a sound of its own.
    async hushed() {
      const tab = await open({ sound: true, browserClock: "2026-12-31T12:00:00Z" });
      await drawn(tab, 5);
      // Up to three times: on a busy computer the recording can begin too late for a chime, or end too early.
      const chimes = async (index) => {
        let notes = [];
        for (let turn = 0; turn < 3 && !(notes.length && notes.every(Boolean)); turn += 1) {
          const [all] = await Promise.all([record(tab, 1.5), tab.waitForTimeout(200).then(() => tab.evaluate(() => chime()))]);
          notes = [880, 1320].map((hertz) => strength(all[index], hertz) > 10 * strength(all[index], 1100) && strength(all[index], hertz) > 0.001);
        }
        return notes;
      };
      await tab.mouse.click(700, 300); // the browser wants a click first
      await tab.evaluate(() => chime());
      await tab.waitForFunction(() => window.soundTaps[0]?.audio.state === "running");
      is("the chime, before anyone listens", await chimes(0), [true, true]);
      await tab.mouse.click(...await at(tab, SIMPLEX));
      await does(tab, "on");
      await tab.getByRole("slider", { name: "Squelch" }).press("Home"); // open, so that there is something to hear all the time
      const mine = (seconds) => heard(tab, seconds, 1);
      const steady = () => until(async () => (await mine()).tones.some((hertz) => Math.abs(hertz - TONE) < 8));
      is("it plays", await steady() || await steady());
      is("the chime, while it plays", await chimes(0), [true, true]);
      is("and it plays on", await until(async () => (await mine()).loud > 0.05));

      const volume = tab.getByRole("slider", { name: "Volume" });
      const saved = () => tab.evaluate(() => JSON.parse(localStorage.getItem("asl-rm-web-sdr-dock"))?.volume);
      const loud = async () => (await mine(0.5)).loud;
      let full = 0; // a busy computer leaves gaps
      await until(async () => { full = await loud(); return full > 0.05; });
      await volume.fill("35");
      is("the volume: quieter", await until(async () => { const half = await loud(); return half > 0.005 && half < full * 0.6; }));
      is("the volume: remembered", await saved(), 0.35);
      await volume.fill("0");
      await does(tab, "muted");
      await tab.waitForTimeout(200);
      is("the volume: nothing at 0", await loud() < 1e-6);
      is("at 0 nobody listens", [await now(tab), await tab.locator(".web-sdr-play").innerText(), await tab.evaluate(() => webSdr.listen.active), await saved()], ["🔇 146.520 FM, muted", "Listen", false, 0.35]);
      if (shots) await tab.screenshot({ path: `${shots}/muted.png` });
      await tab.locator(".web-sdr-play").click();
      await does(tab, "on");
      is("Listen brings back the last that could be heard", [await volume.inputValue(), await until(async () => await loud() > 0.005)], ["35", true]);

      const stops = async () => {
        await tab.evaluate(() => window.soundTaps[1].audio.suspend());
        await does(tab, "blocked");
      };
      await stops();
      is("the browser stops it: it says so, beside Listen", [await now(tab), await tab.locator(".web-sdr-play").innerText(), await tab.evaluate(() => webSdr.listen.active)], ["146.520 FM Your browser stopped the sound", "Listen", false]);
      if (shots) await tab.screenshot({ path: `${shots}/blocked.png` });
      await tab.evaluate(() => document.dispatchEvent(new Event("visibilitychange"))); // the tab shows
      await does(tab, "on");
      is("back within a minute: it resumes", [await now(tab), await until(async () => await loud() > 0.005)], ["🔊 146.520 FM", true]);
      await stops();
      const connected = tab.sockets.length;
      await tab.clock.fastForward(10_000);
      await tab.clock.fastForward(51_000);
      await does(tab, "off");
      await tab.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
      await tab.evaluate(() => window.soundTaps[1].audio.resume());
      is("after a minute: silence, and it still says so", [await loud(), await now(tab)], [0, "146.520 FM Your browser stopped the sound"]);
      await tab.locator(".web-sdr-play").click();
      await does(tab, "on");
      is("until someone clicks", [await now(tab), await until(async () => await loud() > 0.005)], ["🔊 146.520 FM", true]);
      is("with a connection of its own at most", tab.sockets.length <= connected + 1);
      await tab.reload();
      await drawn(tab, 5);
      is("the volume: still that after a reload", await tab.locator(".web-sdr-volume").inputValue(), "35");
      await done("hushed", tab);
    },

    // The squelch sets itself, so an empty channel is silent from the first moment, and whoever talks is heard. By hand it can be
    // anything, until Auto or another band.
    async squelches() {
      let socket = null;
      const tab = await open({ sound: true, fake: (one) => {
        socket = one;
        one.connectToServer();
      } });
      await drawn(tab, 5);
      const slider = tab.getByRole("slider", { name: "Squelch" });
      const auto = tab.getByRole("button", { name: "Auto", exact: true });
      const play = tab.locator(".web-sdr-play");
      const empty = async (megahertz) => tab.mouse.click(...await at(tab, megahertz));
      await empty(146.2);
      is("nobody on it: silent from the click on", (await heard(tab, 2)).loud, 0);
      is("Auto's level, and the signal below it", await tab.evaluate(() => {
        const { squelch: { auto: itself, level }, signal } = webSdr.listen;
        return [itself, Math.abs(level + 40.8) < 0.5, Math.abs(signal + 50.8) < 0.5];
      }), [true, true, true]);
      is("the slider shows it", [await slider.inputValue(), await slider.getAttribute("aria-valuetext"), await auto.getAttribute("aria-pressed")], ["-41", "-41 dB", "true"]);
      await empty(SIMPLEX);
      is("somebody talks: it opens", await plays(tab));
      if (shots) await tab.screenshot({ path: `${shots}/squelch-open.png` });
      is("and shuts after them", await until(async () => (await heard(tab)).loud === 0));
      is("the signal says the same", await until(() => tab.evaluate(() => webSdr.listen.signal < webSdr.listen.squelch.level)));

      await empty(146.2);
      await does(tab, "on");
      await slider.press("Home");
      is("by hand, fully open: hiss", await until(async () => (await heard(tab)).loud > 0.005));
      is("by hand: Auto is off", [await auto.getAttribute("aria-pressed"), await slider.getAttribute("aria-valuetext"), sent(tab).at(-1)], ["false", "open", { squelch_level: -150 }]); // heard, so it was sent
      if (shots) await tab.screenshot({ path: `${shots}/squelch-by-hand.png` });
      const before = sent(tab).length;
      const took = await slider.evaluate((element) => new Promise((next) => {
        const began = performance.now();
        let level = -120;
        const move = setInterval(() => {
          element.value = level += 1;
          element.dispatchEvent(new Event("input", { bubbles: true }));
          if (level === -20) { clearInterval(move); next(performance.now() - began); }
        }, 10);
      }));
      is("dragged: its last place arrives", await until(() => sent(tab).at(-1).squelch_level === -20));
      is("dragged: with few messages", sent(tab).length - before <= took / 200 + 2);
      await empty(146.3);
      is("by hand it stays for another frequency", await until(() => sent(tab).at(-2).offset_freq === -600_000) && sent(tab).at(-2).squelch_level, -20);
      await auto.press("Enter");
      is("Auto: back to its own", await until(async () => sent(tab).at(-1).squelch_level === "auto" && await auto.getAttribute("aria-pressed") === "true"));

      // Readings without end: the bar moves once a frame at most, and a screen reader is told of none of them.
      const painted = tab.evaluate(async () => {
        let [moves, words] = [0, 0];
        const bar = new MutationObserver((all) => { moves += all.length; });
        bar.observe(document.querySelector(".web-sdr-meter"), { attributes: true, subtree: true });
        const said = new MutationObserver((all) => { words += all.length; });
        for (const element of document.querySelectorAll(".web-sdr [role=status], .web-sdr-level")) said.observe(element, { attributes: true, characterData: true, childList: true, subtree: true });
        const frames = await new Promise((next) => {
          let count = 0;
          const end = performance.now() + 1000;
          const frame = () => { count += 1; if (performance.now() < end) requestAnimationFrame(frame); else next(count); };
          requestAnimationFrame(frame);
        });
        return { few: moves <= 2 * frames + 2, some: moves > 0, words, hidden: document.querySelector(".web-sdr-meter").getAttribute("aria-hidden") };
      });
      for (let turn = 0; turn < 3000; turn += 1) socket.send(JSON.stringify({ type: "smeter", value: 10 ** -(3 + (turn % 20) / 10) }));
      is("readings without end", await painted, { few: true, some: true, words: 0, hidden: "true" });

      await slider.press("End");
      await play.click();
      const config = (value) => socket.send(JSON.stringify({ type: "config", value }));
      config({ samp_rate: 2_048_000, profile_id: "2m-high" });
      config({ center_freq: 147_000_000 });
      await tab.waitForFunction(() => document.querySelector(".web-sdr-band").innerText.includes("145.976"));
      await tab.waitForFunction(() => !webSdr.frame);
      is("another band: Auto again", await auto.getAttribute("aria-pressed"), "true");
      await tab.reload();
      await drawn(tab, 5);
      is("a reload: nothing of it is remembered", [await tab.evaluate(() => webSdr.listen.squelch), await tab.evaluate(() => Object.keys(localStorage).filter((key) => /squelch/i.test(key + localStorage[key])))], [{ auto: true, level: null }, []]);
      await done("squelches", tab);
    },

    // The menu beside what is playing, and the digital modes, which have no squelch.
    async modes() {
      for (const [theme, width] of [["dark", 1440], ["light", 700], ["dark", 641]]) {
        const tab = await open({ theme, width, fake: (one) => {
          const server = one.connectToServer();
          server.onMessage((text) => one.send(typeof text === "string" && text.includes('"features"') ? text.replace('"digital_voice_m17": true', '"digital_voice_m17": false') : text));
        } });
        await drawn(tab, 5);
        const menu = tab.getByRole("combobox", { name: "Mode" });
        const squelch = tab.getByRole("slider", { name: "Squelch" });
        is(`modes, ${width}: none before something is tuned`, [await menu.isVisible(), await squelch.isVisible()], [false, false]);
        await mark(tab, "Ridge Hill").click();
        await does(tab, "on");
        is(`modes, ${width}: all but the one it lacks`, [await menu.locator("option").allInnerTexts(), await menu.inputValue()], [["FM", "AM", "USB", "LSB", "CW", "DMR", "YSF", "D-STAR", "NXDN", "P25"], "nfm"]);
        const inside = async (what) => {
          const [dock, head, fall] = [await box(tab, ".web-sdr"), await box(tab, ".web-sdr-head"), await box(tab, ".web-sdr-fall")];
          const parts = await tab.locator(".web-sdr-head :is(button, select, input, a)").evaluateAll((all) => all.map((one) => one.getBoundingClientRect()).filter((one) => one.width).every(({ left, right }) => left >= 0 && right <= innerWidth));
          is(`${what}, ${width}: there is room`, [parts, head.bottom <= fall.top, fall.bottom - fall.top >= 80, Math.round(dock.bottom), await tab.evaluate(() => document.documentElement.scrollWidth <= innerWidth)], [true, true, true, 900, true]);
          if (shots) await tab.screenshot({ path: `${shots}/${what}-${theme}-${width}.png` });
        };
        await inside("mode-fm");
        const count = (await sends(tab, 3)).length;
        await menu.selectOption("DMR");
        await does(tab, "on");
        is(`modes, ${width}: what it sends`, await sends(tab, count + 3, 1 + count), ["connectionproperties", { squelch_level: -150, offset_freq: 400_000, mod: "dmr", low_cut: -6250, high_cut: 6250, secondary_mod: false }, "start"]);
        is(`modes, ${width}: what it says`, [await now(tab), await squelch.isVisible(), await tab.getByRole("button", { name: "Auto", exact: true }).isVisible()], ["🔊 Ridge Hill 147.300 DMR", false, false]);
        await inside("mode-dmr");
        await tab.locator(".web-sdr-play").click();
        is(`modes, ${width}: Stop closes the squelch and goes to FM`, (await sends(tab, count + 5)).slice(count + 3), [{ squelch_level: 100 }, { mod: "nfm", low_cut: -4000, high_cut: 4000, secondary_mod: false }]);
        await menu.selectOption("USB");
        is(`modes, ${width}: picked after Stop it plays nothing`, [await now(tab), await tab.evaluate(() => webSdr.listen.state), sent(tab).length], ["Ridge Hill 147.300 USB", "off", count + 5]);
        await mark(tab, "Ridge Hill").click();
        is(`modes, ${width}: the next click is FM again`, [await now(tab), await menu.inputValue()], ["🔊 Ridge Hill 147.300 FM", "nfm"]);
        await done(`modes, ${width}`, tab);
      }
    },

    // The band changes under a listener. Here only for this page, by messages put in between.
    // Who talks on a digital frequency, in the dock. What is made of each message is tested in tests/test_web_sdr_calls.py.
    async calls() {
      for (const [width, theme] of [[1440, "dark"], [1280, "light"], [1024, "dark"], [700, "light"], [641, "dark"], [2560, "light"]]) {
        const talk = talks();
        const tab = await open({ width, theme, fake: talk.fake });
        await drawn(tab, 5);
        const rows = async () => [await box(tab, ".web-sdr-head"), await box(tab, ".web-sdr-fall")].map(({ top, bottom }) => [top, bottom]);
        const idle = await rows();
        await mark(tab, "Ridge Hill").click();
        await does(tab, "on");
        is(`calls, ${width}: to start listening leaves the rows as they were`, await rows(), idle);
        await tab.getByRole("combobox", { name: "Mode" }).selectOption("DMR");
        await does(tab, "on");
        is(`calls, ${width}: nor does a digital mode change them`, [await rows(), await lines(tab)], [idle, []]);
        const before = await places(tab, ".web-sdr");
        is(`calls, ${width}: two at once`, [await talk.shows(tab, 2, PAT, LONG), await lines(tab)], [true, ["Slot 1 N0APP Pat TG 64999", "Slot 2 N0XKD <b>Robin</b><img src=x> TG 64999"]]);
        is(`calls, ${width}: as they come nothing moves`, await places(tab, ".web-sdr"), before);
        is(`calls, ${width}: as text`, [await tab.locator(".web-sdr-calls :is(b, img)").count(), await tab.locator(".web-sdr-call.second").getAttribute("title")], [0, "Slot 2 · N0XKD <b>Robin</b><img src=x> · TG 64999"]);
        const second = await box(tab, ".web-sdr-call.second");
        is(`calls, ${width}: they are inside the dock's line`, [second.right <= width, second.bottom <= (await box(tab, ".web-sdr-head")).bottom, await tab.evaluate(() => document.documentElement.scrollWidth <= innerWidth)], [true, true, true]);
        is(`calls, ${width}: a talkgroup isn't cut off for a name`, await tab.locator(".web-sdr-call-to").evaluateAll((all) => all.every((one) => one.scrollWidth <= one.clientWidth + 1)));
        if (shots) await tab.screenshot({ path: `${shots}/calls-${theme}-${width}.png` });
        await talk.shows(tab, 1, { protocol: "DMR", slot: "0" }, LONG);
        is(`calls, ${width}: one that ends leaves the other where it is`, [await lines(tab), (await box(tab, ".web-sdr-call")).top], [["Slot 2 N0XKD <b>Robin</b><img src=x> TG 64999"], second.top]);
        if (width === 1440) {
          // A screen reader: who talks, a moment later, and no more of it however much comes.
          const said = tab.locator(".web-sdr-calls [role=status]");
          await talk.shows(tab, 2, PAT);
          is("calls: a screen reader is told who talks", await until(async () => (await said.textContent()).includes("N0APP Pat, talkgroup 64999, slot 1")));
          talk.hush();
          const words = tab.evaluate(() => new Promise((next) => {
            let count = 0;
            const look = new MutationObserver((all) => { count += all.length; });
            for (const element of document.querySelectorAll(".web-sdr [role=status]")) look.observe(element, { characterData: true, childList: true, subtree: true });
            setTimeout(() => next(count), 2500);
          }));
          for (let turn = 0; turn < 3000; turn += 1) talk.say({ ...PAT, source: String(1999100 + turn), talkeralias: `N0APP Number ${turn}` });
          is("calls: and of 3000 new ones in a moment at most once", await words <= 1);
        }
        await talk.shows(tab, 2, PAT, LONG);
        is(`calls, ${width}: Stop clears them at once`, await tab.evaluate(() => {
          document.querySelector(".web-sdr-play").click();
          return new Promise((next) => { requestAnimationFrame(() => requestAnimationFrame(() => next([document.querySelectorAll(".web-sdr-call").length, document.querySelector(".web-sdr-calls [role=status]").textContent]))); });
        }), [0, ""]);
        talk.send("receiver_details", { receiver_name: "The made-up Web SDR of a society with a long name" });
        talk.send("profiles", [{ id: "vhf|2m", name: "VHF with a long name for a band" }, { id: "uhf|70cm", name: "UHF 70 cm" }]);
        await named(tab, "VHF with");
        is(`calls, ${width}: long names push nothing over anything else`, await tab.evaluate(() => {
          const boxes = [...document.querySelectorAll(".web-sdr-which, .web-sdr-radio, .web-sdr-sound > *, .web-sdr-buttons > *")].filter((one) => one.getClientRects().length).map((one) => one.getBoundingClientRect());
          return boxes.every((one, index) => one.left >= 0 && one.right <= innerWidth && boxes.every((other, at) => at <= index || one.right <= other.left + 0.5 || other.right <= one.left + 0.5 || one.bottom <= other.top + 0.5 || other.bottom <= one.top + 0.5));
        }));
        talk.end();
        await done(`calls, ${width}`, tab);
      }

      // The made-up DMR repeater: a name while its signal is there, and none when it has gone.
      const tab = await open({ sound: true });
      await drawn(tab, 5);
      await tab.mouse.click(...await at(tab, 147.18)); // a real click, or a browser may not play
      await tab.getByRole("combobox", { name: "Mode" }).selectOption("DMR");
      const cycle = { timeout: 60_000 }; // the callers' script is 41 seconds long
      await tab.waitForFunction(() => document.querySelector(".web-sdr-call")?.textContent.includes("N0XKD Robin") && document.querySelectorAll(".web-sdr-call").length === 2, null, cycle);
      is("calls: the demo's callers, one in each slot", (await lines(tab))[0], "Slot 1 N0XKD Robin TG 64999");
      is("calls: and they are heard", await until(async () => (await heard(tab)).loud > 0.01));
      if (shots) await tab.screenshot({ path: `${shots}/calls-demo.png` });
      await tab.waitForFunction(() => !document.querySelector(".web-sdr-call"), null, cycle);
      is("calls: after them it is quiet", await until(async () => (await heard(tab)).loud === 0));
      await done("calls, the demo's", tab);
    },

    async moves() {
      for (const [theme, width] of [["dark", 1440], ["light", 700]]) {
        let socket = null;
        const tab = await open({ theme, width, fake: (one) => {
          socket = one;
          one.connectToServer();
        } });
        const config = (value) => socket.send(JSON.stringify({ type: "config", value }));
        await drawn(tab, 5);
        await mark(tab, "Ridge Hill").click();
        await does(tab, "on");
        const marks = await tab.locator(".web-sdr-mark").evaluateAll((all) => all.map((mark) => mark.getBoundingClientRect()).map(({ left, right }) => left >= 0 && right <= innerWidth));
        is(`moves, ${width}: the repeaters are all there`, marks, [true, true]);
        const fitted = async (what) => {
          const [dock, head, fall] = [await box(tab, ".web-sdr"), await box(tab, ".web-sdr-head"), await box(tab, ".web-sdr-fall")];
          is(`${what}, ${width}: there is room`, [head.bottom <= fall.top, fall.bottom - fall.top >= 80, Math.round(dock.bottom), await tab.evaluate(() => document.querySelector(".web-sdr-head").scrollWidth <= innerWidth)], [true, true, 900, true]);
          if (shots) await tab.screenshot({ path: `${shots}/${what}-${theme}.png` });
        };
        await fitted("listening");
        config({ samp_rate: 2_048_000, profile_id: "2m-high" });
        config({ center_freq: 147_000_000 });
        await tab.waitForFunction(() => document.querySelector(".web-sdr-band").innerText.includes("145.976"));
        await does(tab, "on");
        is(`moves, ${width}: in range it carries on`, await now(tab), "🔊 Ridge Hill 147.300 FM");
        config({ samp_rate: 2_048_000, profile_id: "70cm" });
        config({ center_freq: 444_000_000 });
        await does(tab, "off");
        is(`moves, ${width}: out of range it says why`, [await now(tab), await tab.locator(".web-sdr-play").isVisible()], ["Audio stopped: the radio moved to VHF 70 cm.", false]);
        await fitted("moved-away");
        config({ samp_rate: 2_400_000, profile_id: "2m" });
        config({ center_freq: 146_900_000 });
        await named(tab, "VHF 2 m");
        is(`moves, ${width}: and back, it waits for a click`, [await now(tab), await tab.locator(".web-sdr-play").innerText()], ["Ridge Hill 147.300 FM", "Listen"]);
        await tab.locator(".web-sdr-play").click();
        await does(tab, "on");
        const pick = tab.getByRole("combobox", { name: "Radio" });
        await pick.selectOption("UHF 70 cm");
        await named(tab, "UHF 70 cm");
        is(`moves, ${width}: another radio stops it`, [await tab.evaluate(() => webSdr.listen.state), await now(tab)], ["off", "Click a repeater or the waterfall to listen"]);
        await done(`moves, ${width}`, tab);
      }
    },

    // The Web SDR's own page: a link for people who are logged in.
    async own() {
      const tab = await open();
      await named(tab, "VHF");
      const link = tab.getByRole("link", { name: "Web SDR's page" });
      is("own page: a new tab that can't reach back", await link.evaluate((a) => [a.href, a.target, a.rel]), [`${site}/demo-web-sdr/`, "_blank", "noopener"]);
      const [opened] = await Promise.all([tab.context().waitForEvent("page"), link.click()]);
      await opened.waitForLoadState();
      is("own page: says it is made up", (await opened.locator("body").innerText()).includes("This Web SDR is made up."));
      for (const [width, scheme] of [[1440, "dark"], [1440, "light"], [360, "dark"]]) {
        await opened.emulateMedia({ colorScheme: scheme });
        await opened.setViewportSize({ width, height: 800 });
        is(`own page, ${width}: no sideways scroll`, await opened.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
        if (shots) await opened.screenshot({ path: `${shots}/own-${width}-${scheme}.png` });
      }
      await opened.getByRole("button", { name: "Start" }).click();
      await opened.waitForLoadState();
      is("own page: a button comes back to it", opened.url(), `${site}/demo-web-sdr/`);
      await done("own page", tab);
      const visitor = await open({ login: false });
      await named(visitor, "VHF");
      is("own page: no link for who isn't logged in", await visitor.locator(".web-sdr a").count(), 0);
      await done("own page, a visitor", visitor);
    },

    // Repeaters close together, and at the band's ends.
    async crowd() {
      const near = { "Summit": "147.320", "Broad Mesa": "147.340 MHz", "Low end": "145.701", "A long name at the high end": "148.095", "Shares one": "146.94" };
      const more = (tab) => tab.route("**/api/bootstrap", async (route) => {
        const reply = await route.fetch();
        const boot = await reply.json();
        Object.entries(near).forEach(([label, frequency], index) => boot.nodes.push({ id: `${1970 + index}`, label, frequency, role: "", extras: [], voters: [] }));
        await route.fulfill({ response: reply, json: boot });
      });
      for (const width of [1440, 700]) {
        const tab = await open({ width, before: more });
        await named(tab, "VHF");
        const found = await tab.evaluate(() => {
          const ends = [...document.querySelectorAll(".web-sdr-lines line")].map((line) => Number(line.getAttribute("x2")) / innerWidth);
          const marks = [...document.querySelectorAll(".web-sdr-mark")].map((mark) => [mark.title, mark.getBoundingClientRect()]);
          return {
            titles: marks.map(([title]) => title),
            apart: marks.every(([, { left, right }], index) => left >= 0 && right <= innerWidth && (!index || left > marks[index - 1][1].right)),
            lines: marks.every(([title], index) => Math.abs(145.7 + ends[index] * 2.4 - Number(title.split(" ").pop())) < 0.001),
          };
        });
        is(`crowd, ${width}`, found, { titles: ["Low end 145.701", "Valley, Shares one 146.940", "Ridge Hill 147.300", "Summit 147.320", "Broad Mesa 147.340", "A long name at the high end 148.095"], apart: true, lines: true });
        if (shots) await tab.screenshot({ path: `${shots}/crowd-${width}.png` });
        await done(`crowd, ${width}`, tab);
      }
    },

    // The site's bookmarks: a quieter row with a name where there is room, each to be clicked in its own mode.
    async bookmarks() {
      const few = [[145.71, "At the low edge"], [146.52, "Simplex calling"], [146.5402, "Sideband", "usb"], [146.9405, "Hidden by Valley"], [147.18, "Stony Creek", "dmr"],
        [147.4, "Fusion", "ysf"], [147.5, "Broadcast", "wfm"], [147.66, "Transit", "tetra"], [148.095, "A long name at the high edge"], [447.5, "Another band"]];
      const many = Array.from({ length: 200 }, (_, index) => [145.701 + index * 0.012, `Channel ${index}`, index % 4 ? "nfm" : "am"]);
      // A Web SDR without YSF.
      const without = (socket) => {
        const server = socket.connectToServer();
        server.onMessage((message) => {
          if (typeof message === "string" && message.startsWith('{"type": "modes"')) {
            const modes = JSON.parse(message);
            modes.value = modes.value.filter(({ modulation }) => modulation !== "ysf");
            socket.send(JSON.stringify(modes));
          } else {
            socket.send(message);
          }
        });
      };
      // Every one is under the mouse somewhere, and nothing of one is on another or outside the window.
      const row = (tab) => tab.evaluate(() => {
        const all = [...document.querySelectorAll(".web-sdr-book")];
        const boxes = all.map((book) => {
          const { left, right, top, height } = book.getBoundingClientRect();
          const name = book.firstChild.getBoundingClientRect();
          const tick = book.classList.contains("tick");
          return { left, right, tick, found: document.elementFromPoint((left + right) / 2, top + height / 2)?.closest("button") === book, whole: tick || (name.left >= left - 0.5 && name.right <= right + 0.5) };
        });
        return {
          count: all.length,
          apart: boxes.every(({ left, right, tick }, index) => left >= 0 && right <= innerWidth + 0.05 && (!index || left >= boxes[index - 1].right + (tick && boxes[index - 1].tick ? -0.05 : 3.9))),
          found: boxes.every(({ found }) => found),
          whole: boxes.every(({ whole }) => whole),
          stops: all.filter((book) => book.tabIndex === 0).length,
        };
      });
      const right = (count) => ({ count, apart: true, found: true, whole: true, stops: 1 });
      const all = (tab, name) => tab.locator(".web-sdr-book", { hasText: name }).locator(".web-sdr-book-all");
      for (const [theme, width] of [["dark", 1440], ["light", 700]]) {
        const what = `bookmarks, ${width}`;
        const tab = await open({ theme, width, before: given(few), fake: without });
        await tab.waitForFunction(() => document.querySelector('.web-sdr-book[aria-disabled="true"]'));
        await drawn(tab, 5);
        is(`${what}: a row of them`, await row(tab), right(8));
        is(`${what}: the scale has room for it`, await tab.evaluate(() => {
          const [marks, books, tick] = [".web-sdr-mark", ".web-sdr-books", ".web-sdr-tick"].map((one) => document.querySelector(one).getBoundingClientRect());
          return marks.bottom <= books.top && books.bottom <= tick.top;
        }));
        const fall = await box(tab, ".web-sdr-fall");
        is(`${what}: and the waterfall keeps its own`, [fall.bottom - fall.top >= 80, Math.round(fall.bottom), await tab.evaluate(() => document.documentElement.scrollWidth <= innerWidth)], [true, 900, true]);
        const book = (name) => tab.locator(".web-sdr").getByRole("button", { name });
        is(`${what}: modes other than FM are labeled`, await tab.locator(".web-sdr-book-name").allTextContents(),
          ["At the low edge", "Simplex calling", "Sideband USB", "Stony Creek DMR", "Fusion YSF", "Broadcast WFM", "Transit TETRA", "A long name at the high edge"]);
        await book("At the low edge").hover();
        is(`${what}: the mouse names it, inside the window`, [await all(tab, "At the low edge").isVisible(), (await box(tab, ".web-sdr-book:hover .web-sdr-book-all")).left >= 0], [true, true]);
        await book("Stony Creek").click();
        await does(tab, "on");
        is(`${what}: one plays in its own mode`, [await now(tab), sent(tab)[1].mod, sent(tab)[1].offset_freq, await book("Stony Creek").getAttribute("aria-current")], ["🔊 Stony Creek 147.180 DMR", "dmr", 280_000, "true"]);
        const beside = async () => [await tab.getByRole("combobox", { name: "Mode" }).evaluate((menu) => menu.selectedOptions[0].text), await tab.getByRole("slider", { name: "Squelch" }).isVisible()];
        is(`${what}: with its mode in the menu, and no squelch`, await beside(), ["DMR", false]);
        await book("Transit").click();
        is(`${what}: also in one that only the Web SDR has`, [await now(tab), sent(tab).at(-2).mod, sent(tab).at(-2).low_cut], ["🔊 Transit 147.660 TETRA", "tetra", -12500]);
        is(`${what}: and the menu has that too`, await beside(), ["TETRA", false]);
        const before = sent(tab).length;
        await book("Fusion").hover();
        is(`${what}: one it can't play says why`, await all(tab, "Fusion").innerText(), "Fusion 147.400 YSF The Web SDR has no YSF");
        if (shots) await tab.screenshot({ path: `${shots}/bookmarks-${theme}.png` });
        await book("Broadcast").hover();
        is(`${what}: also where it's the page that can't`, [await all(tab, "Broadcast").innerText(), await book("Broadcast").getAttribute("aria-disabled")], ["Broadcast 147.500 WFM This page can't play WFM", "true"]);
        await book("Fusion").click({ force: true });
        is(`${what}: and doesn't try`, [await now(tab), sent(tab).length], ["🔊 Transit 147.660 TETRA", before]);

        const label = tab.locator(".web-sdr-aim span");
        await tab.mouse.move(...await at(tab, 146.5402, width === 1440 ? 5 : 0));
        is(`${what}: the waterfall snaps to one`, await label.innerText(), "Sideband 146.5402 USB");
        await tab.mouse.move(...await at(tab, 146.9405));
        is(`${what}: but to the repeater where both are`, await label.innerText(), "Valley 146.940 FM");
        await tab.mouse.move(...await at(tab, 147.4));
        is(`${what}: and not to one that can't be played`, /^147\.(395|400|405) FM$/.test(await label.innerText()));
        await tab.mouse.move(300, 200);

        await mark(tab, "Ridge Hill").focus();
        await tab.keyboard.press("Tab");
        const on = () => tab.evaluate(() => document.activeElement.getAttribute("aria-label"));
        is(`${what}: the keyboard comes to the last one clicked`, await on(), "Fusion 147.400 YSF (The Web SDR has no YSF)");
        await tab.keyboard.press("Home");
        await tab.keyboard.press("ArrowLeft");
        await tab.keyboard.press("ArrowRight");
        is(`${what}: and goes from one to the next`, [await on(), await all(tab, "Simplex calling").isVisible()], ["Simplex calling 146.520 FM", true]);
        await tab.keyboard.press("Enter");
        is(`${what}: Enter listens`, [await now(tab), await beside()], ["🔊 Simplex calling 146.520 FM", ["FM", true]]);
        await tab.keyboard.press("End");
        is(`${what}: to the last`, [await on(), (await box(tab, ".web-sdr-book:focus .web-sdr-book-all")).right <= width], ["A long name at the high edge 148.095 FM", true]);
        await tab.keyboard.press("Tab");
        is(`${what}: then the waterfall`, await tab.evaluate(() => document.activeElement.className), "web-sdr-tuner");
        await done(what, tab);
      }
      // As many as there can be.
      const tab = await open({ width: 2560, before: given(many) });
      await named(tab, "VHF");
      for (const width of [2560, 1440, 700]) {
        await tab.setViewportSize({ width, height: 900 });
        await tab.waitForFunction((wide) => document.querySelector(".web-sdr-scale").clientWidth === wide && document.querySelector(".web-sdr-book:last-child").getBoundingClientRect().right > wide - 20
          && document.querySelector(".web-sdr-book:last-child").getBoundingClientRect().right <= wide + 1, width);
        is(`200 bookmarks, ${width}`, await row(tab), right(200));
        await tab.locator(".web-sdr-book").nth(150).hover();
        is(`200 bookmarks, ${width}: the mouse names one`, await tab.locator(".web-sdr-book-all:visible").allInnerTexts(), ["Channel 150 147.501 FM"]);
        if (shots) await tab.screenshot({ path: `${shots}/bookmarks-200-${width}.png` });
      }
      await done("200 bookmarks", tab);
    },

    // The Admin page's list of them.
    async listed() {
      for (const [theme, width] of [["dark", 1440], ["light", 390]]) {
        const what = `the list, ${width}`;
        const tab = await open({ theme, width, height: 900, path: "/?view=admin&tab=web-sdr" });
        tab.on("dialog", (dialog) => dialog.accept());
        const [form, rows] = [tab.locator("#web-sdr-bookmark-form"), tab.locator("#web-sdr-bookmarks-table tbody tr")];
        const button = (name) => tab.getByRole("button", { name, exact: true });
        const fill = async (name, frequency, mode) => {
          await form.getByLabel("Name").fill(name);
          await form.getByLabel("Frequency").fill(frequency);
          if (mode) await form.getByLabel("Mode").selectOption(mode);
          await form.locator("[type=submit]").click();
        };
        const shown = () => rows.allInnerTexts().then((texts) => texts.map((text) => text.replace(/\s+/g, " ").trim()));
        await tab.getByText("No bookmarks yet.").waitFor();
        await button("Add bookmark").first().click();
        is(`${what}: the 11 modes`, await form.locator("option").allInnerTexts(), ["FM", "AM", "USB", "LSB", "CW", "DMR", "YSF", "D-STAR", "NXDN", "P25", "M17"]);
        await fill("Foxhunt", "146,565");
        await tab.locator("#web-sdr-bookmark-error", { hasText: "in MHz" }).waitFor();
        if (shots) await tab.screenshot({ path: `${shots}/list-form-${theme}.png` });
        await fill("Foxhunt", "146.565", "D-STAR");
        await until(async () => await rows.count() === 1);
        await button("Add bookmark").first().click();
        await fill("The valley's own", "146.9404");
        await until(async () => await rows.count() === 2);
        is(`${what}: what is kept, and why one doesn't show`, await shown(), ["Foxhunt 146.565 D-STAR EditDelete", "The valley's own Not shown: Valley is on this frequency 146.9404 FM EditDelete"]);
        is(`${what}: no sideways scroll`, await tab.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
        if (shots) await tab.screenshot({ path: `${shots}/list-${theme}.png`, fullPage: true });
        // Another admin changes it while the form is open, and again before it is deleted.
        const other = (data) => tab.context().request.fetch(`${site}/api/bookmarks/146565000`, { method: "PUT", data: { frequency: 146_565_000, ...data } });
        await button("Edit Foxhunt, 146.565").click();
        await other({ name: "Theirs", mode: "am", was: { name: "Foxhunt", mode: "dstar" } });
        await fill("Mine", "146.565", "USB");
        await tab.locator("#web-sdr-bookmark-error:not(:empty)").waitFor();
        is(`${what}: what another admin changed isn't undone unseen`, [await tab.locator("#web-sdr-bookmark-error").innerText(), (await shown())[0], await form.evaluate((one) => one.elements.name.value)],
          ["What is on 146.565 MHz changed meanwhile, so nothing was saved. It is Theirs, AM now. Save again to change that.", "Theirs 146.565 AM EditDelete", "Mine"]);
        if (shots) await tab.screenshot({ path: `${shots}/list-changed-${theme}.png` });
        await form.locator("[type=submit]").click();
        await rows.first().getByText("Mine").waitFor();
        await other({ name: "Theirs", mode: "am", was: { name: "Mine", mode: "usb" } });
        await button("Delete Mine, 146.565").click();
        await tab.getByText("so nothing was deleted").waitFor();
        is(`${what}: nor deleted`, (await shown())[0], "Theirs 146.565 AM EditDelete");
        await other({ name: "Foxhunt", mode: "dstar", was: { name: "Theirs", mode: "am" } });
        await tab.locator("#page-refresh").click();
        await button("Edit Foxhunt, 146.565").click();
        is(`${what}: the form has what is there`, await form.evaluate((one) => [one.elements.name.value, one.frequency.value, one.mode.value]), ["Foxhunt", "146.565", "dstar"]);
        await fill("Foxhunt", "146.580", "FM");
        await rows.first().getByText("146.580").waitFor();
        is(`${what}: the keyboard isn't lost`, await tab.evaluate(() => document.activeElement !== document.body));
        for (const name of ["Delete The valley's own, 146.9404", "Delete Foxhunt, 146.580"]) await button(name).click();
        await tab.getByText("No bookmarks yet.").waitFor();
        tab.trouble = tab.trouble.filter((text) => !/status of 4(00|09)/.test(text)); // the refused frequency and changes
        await done(what, tab);
      }
    },

    // Copying the Web SDR's own bookmarks into that list.
    async copies() {
      for (const [theme, width] of [["dark", 1440], ["light", 390], ["dark", 360]]) {
        const what = `the copy, ${width}`;
        const tab = await open({ theme, width, height: 800, path: "/?view=admin&tab=web-sdr" });
        const [dialog, own, rows] = [tab.locator("#web-sdr-copy-dialog"), tab.locator(".web-sdr-own"), tab.locator("#web-sdr-bookmarks-table tbody tr")];
        const [said, go, room] = [tab.locator("#web-sdr-copy-said"), tab.locator("#web-sdr-copy-go"), tab.locator("#web-sdr-copy-room")];
        const start = tab.locator("#web-sdr-copy:enabled");
        const text = async (one) => (await one.innerText()).replace(/\s+/g, " ").trim();
        const entry = (name) => own.filter({ has: tab.getByText(name, { exact: true }) });
        const ticked = () => tab.locator(".web-sdr-own:has(:checked) .web-sdr-own-name").allInnerTexts();
        const ask = (method, path, data) => tab.context().request.fetch(`${site}/api/bookmarks${path}`, { method, ...(data ? { data } : {}) });
        const fits = async (when) => is(`${what}: ${when}: nothing is cut off or under the button`, await tab.evaluate(() => {
          const [dialog, body, foot] = ["#web-sdr-copy-dialog", ".web-sdr-copy-body", ".web-sdr-copy-foot"].map((one) => document.querySelector(one));
          const [outer, inner, end] = [dialog, body, foot].map((one) => one.getBoundingClientRect());
          return [document.documentElement.scrollWidth <= innerWidth, body.scrollWidth <= body.clientWidth, outer.left >= 0 && outer.right <= innerWidth && outer.top >= 0 && outer.bottom <= innerHeight,
            inner.bottom <= end.top + 0.5 && end.bottom <= outer.bottom + 0.5];
        }), [true, true, true, true]);

        // A check that runs gives way, and can be pressed again.
        const check = tab.locator("#web-sdr-check button");
        await start.waitFor();
        await tab.evaluate(() => { // in one go, since a check can be over in no time
          document.querySelector("#web-sdr-check button").click();
          $("web-sdr-copy").focus();
          $("web-sdr-copy").click();
        });
        is(`${what}: a check that ran is over`, [await check.getAttribute("aria-disabled"), await tab.locator("#web-sdr-check .web-sdr-found").innerText()], [null, ""]);
        const radio = (name) => tab.locator(".web-sdr-copy-radios").getByRole("button", { name, exact: true });
        await radio("VHF").waitFor();
        is(`${what}: with several radios it asks which, and has hung up`, [await text(said), await until(() => tab.sockets.every((one) => one.closed()))], ["The Web SDR has 2 radios. Whose bookmarks do you want to see?", true]);
        if (shots) await tab.screenshot({ path: `${shots}/copy-radios-${width}.png` });
        await radio("VHF").press("Enter");
        await own.first().waitFor();
        is(`${what}: it names the band, and has hung up`, [await text(said), await until(() => tab.sockets.every((one) => one.closed()))], ["From VHF 2 m, 145.7–148.1 MHz.", true]);
        is(`${what}: all it sent was the hello`, tab.sockets.flatMap(({ sent }) => sent.slice(1)), []);
        is(`${what}: nothing is ticked`, [await ticked(), await go.isDisabled(), await text(room)], [[], true, "The list is empty and holds 200: 200 new ones fit."]);
        is(`${what}: what there is`, [await own.count(), await tab.locator(".web-sdr-copy-counts li").count(), await text(entry("Packet node")), await text(entry('<b>Markup</b> & "quotes"'))],
          [10, 4, "Packet node 145.825 FM Packet on the Web SDR", '<b>Markup</b> & "quotes" 147.900 AM']);
        await fits("the checklist");
        if (shots) await tab.screenshot({ path: `${shots}/copy-${width}.png` });

        // By keyboard: from the words to the first box, and on.
        is(`${what}: the keyboard is in the dialog`, await dialog.evaluate((one) => one.contains(document.activeElement)));
        await said.focus();
        for (let turn = 0; turn < 3 && !(await entry("Beacon").locator("input").evaluate((box) => box === document.activeElement)); turn += 1) await tab.keyboard.press(browser.browserType().name() === "webkit" ? "Alt+Tab" : "Tab");
        await tab.keyboard.press("Space");
        is(`${what}: Space ticks one`, [await ticked(), await text(go), await text(room)], [["Beacon"], "Copy 1 bookmark", "The list is empty and holds 200: 199 more new ones fit."]);
        await entry("Driftwood, analog").click();
        await entry("Driftwood").click();
        is(`${what}: of two on one frequency one is ticked`, await ticked(), ["Beacon", "Driftwood"]);
        await entry("Driftwood, analog").click();
        await tab.getByRole("button", { name: "Select all new" }).click();
        is(`${what}: all new ones`, [(await ticked()).length, (await ticked()).includes("Driftwood"), await text(go)], [9, false, "Copy 9 bookmarks"]);
        await tab.mouse.click(5, 5);
        is(`${what}: a stray click beside it loses nothing`, await dialog.isVisible());
        await go.click();
        await dialog.waitFor({ state: "hidden" });
        is(`${what}: they are in the list`, [await rows.count(), await text(tab.locator("#web-sdr-copied")), await tab.evaluate(() => document.activeElement.id)], [9, "Copied 9 bookmarks.", "web-sdr-copy"]);
        is(`${what}: no sideways scroll`, await tab.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
        if (shots) await tab.screenshot({ path: `${shots}/copied-${width}.png`, fullPage: true });

        // Another admin renames one, and then another while the checklist is open.
        const found = (name, frequency, mode = "nfm") => ({ name, frequency: frequency * 1000, mode });
        await ask("PUT", "/146520000", { ...found("Calling", 146520), was: { name: "Simplex calling", mode: "nfm" } });
        await tab.locator("#page-refresh").click();
        await rows.getByText("Calling", { exact: true }).waitFor();
        await start.click();
        await radio("VHF").click();
        await own.first().waitFor();
        is(`${what}: one that differs, both ways`, [await own.count(), await text(entry("Simplex calling")), await ticked()], [2, "Simplex calling 146.520 FM In the list as Calling, FM", []]);
        is(`${what}: the same ones are counted`, await text(tab.locator(".web-sdr-copy-counts li").first()), "8 are in the list already.");
        if (shots) await tab.screenshot({ path: `${shots}/copy-differs-${width}.png` });
        await entry("Simplex calling").click();
        await ask("PUT", "/146520000", { ...found("Theirs", 146520, "am"), was: { name: "Calling", mode: "nfm" } });
        await go.click();
        await tab.locator("#web-sdr-copy-error", { hasText: "146.520 MHz" }).waitFor();
        is(`${what}: what another admin did isn't undone`, [await text(tab.locator("#web-sdr-copy-error")), await text(entry("Simplex calling")), await ticked(), (await (await ask("GET", "")).json()).bookmarks.find((one) => one.frequency === 146520000).name],
          ["What is on 146.520 MHz changed meanwhile, so nothing was copied. Look again at what is ticked.", "Simplex calling 146.520 FM In the list as Theirs, AM", [], "Theirs"]);
        await fits("a refusal");
        if (shots) await tab.screenshot({ path: `${shots}/copy-refused-${width}.png` });
        await entry("Simplex calling").click();
        await go.click();
        await dialog.waitFor({ state: "hidden" });
        await rows.getByText("Simplex calling", { exact: true }).waitFor();
        is(`${what}: ticked again, it takes the Web SDR's`, await text(rows.filter({ hasText: "Simplex calling" })), "Simplex calling 146.520 FM EditDelete");
        for (const { frequency, name, mode } of (await (await ask("GET", "")).json()).bookmarks) await ask("DELETE", `/${frequency}`, { was: { name, mode } });

        // The other radio, and what goes wrong.
        await start.click();
        await radio("UHF 70 cm").click();
        await own.first().waitFor();
        is(`${what}: the other radio's`, [await text(said), tab.sockets.at(-1).sent.slice(1)], ["From UHF 70 cm, 447.4–449.8 MHz.", ['{"params":{"sdr":"uhf"},"type":"setsdr"}']]);
        await tab.keyboard.press("Escape");
        try {
          await press("full");
          await start.click();
          await said.getByText("The Web SDR is full. It is set up right.").waitFor();
          is(`${what}: what goes wrong has Check's words`, await tab.locator(".web-sdr-copy-foot").isVisible(), false);
          if (shots) await tab.screenshot({ path: `${shots}/copy-full-${width}.png` });
        } finally {
          await press("start");
        }
        await tab.getByRole("button", { name: "Try again" }).click();
        await radio("VHF").waitFor();
        await tab.keyboard.press("Escape");
        is(`${what}: every connection is closed`, await until(() => tab.sockets.every((one) => one.closed())));
        tab.trouble = tab.trouble.filter((line) => !/status of 409/.test(line)); // the refused copy
        await done(what, tab);
      }

      // As much as is ever shown of a Web SDR with thousands, one radio and no manners.
      const odd = [null, 7, { name: { toString: 1 }, frequency: 146e6, modulation: {} }, { name: "W".repeat(5000), frequency: 145_700_001, modulation: "nfm" }];
      const many = [...odd, ...Array.from({ length: 5000 }, (_, index) => ({ name: `<img src=x onerror=alert(1)> ${index}`, frequency: 145_701_000 + index * 400, modulation: "nfm" }))];
      const crowd = (socket) => {
        const server = socket.connectToServer();
        server.onMessage((message) => {
          if (typeof message === "string" && message.startsWith('{"type": "bookmarks"')) socket.send(JSON.stringify({ type: "bookmarks", value: many }));
          else if (typeof message === "string" && message.startsWith('{"type": "profiles"')) socket.send(JSON.stringify({ type: "profiles", value: [{ id: "vhf|2m", name: "VHF 2 m" }] }));
          else socket.send(message);
        });
      };
      for (const width of [1440, 360]) {
        const tab = await open({ width, height: 700, path: "/?view=admin&tab=web-sdr", fake: crowd });
        await tab.locator("#web-sdr-copy:enabled").click();
        await tab.locator(".web-sdr-own").first().waitFor();
        const began = Date.now();
        await tab.getByRole("button", { name: "Select all new" }).click();
        await tab.locator("#web-sdr-copy-go", { hasText: "Copy 200 bookmarks" }).waitFor();
        is(`thousands, ${width}: ticked in a moment`, Date.now() - began < 3000);
        is(`thousands, ${width}: what fits, as text, and the button in view`, await tab.evaluate(() => {
          const [body, go] = [document.querySelector(".web-sdr-copy-body"), document.querySelector("#web-sdr-copy-go").getBoundingClientRect()];
          return [document.querySelectorAll(".web-sdr-own img").length, body.scrollWidth <= body.clientWidth, document.documentElement.scrollWidth <= innerWidth, go.bottom <= innerHeight, document.querySelector("#web-sdr-copy-room").textContent];
        }), [0, true, true, true, "The list is empty and holds 200: no more new ones fit."]);
        await tab.locator(".web-sdr-own").nth(300).click();
        is(`thousands, ${width}: one too many`, [await tab.locator("#web-sdr-copy-go").isDisabled(), await tab.locator("#web-sdr-copy-room").innerText()], [true, "The list is empty and holds 200, so only 200 of these 201 new ones fit. Untick 1."]);
        if (shots) await tab.screenshot({ path: `${shots}/copy-thousands-${width}.png` });
        await done(`thousands, ${width}`, tab);
      }

      // A bad address: the list is there, and the copy is off.
      const bad = await open({ width: 390, path: "/?view=admin&tab=web-sdr", before: (tab) => tab.route("**/api/bootstrap", async (route) => {
        const reply = await route.fetch();
        const boot = await reply.json();
        boot.web_sdr_setup = { url: "", problems: ["The address isn't right"] };
        await route.fulfill({ response: reply, json: boot });
      }) });
      await bad.locator("#web-sdr-bookmark-add:enabled").waitFor();
      is("bad address: the copy is off and says why", [await bad.locator("#web-sdr-copy").isDisabled(), await bad.locator("#web-sdr-copied").innerText()], [true, "Copying from the Web SDR is off until its address is right: see Setup above."]);
      if (shots) await bad.screenshot({ path: `${shots}/copy-off.png` });
      await done("bad address", bad);
    },

    // When a page that is only watching lets go. Hours pass here in a moment, by the browser's own clock.
    async hidden() {
      const tab = await open({ browserClock: "2026-12-31T12:00:00Z" });
      await drawn(tab, 5);
      const show = (yes) => tab.evaluate((shows) => {
        Object.defineProperty(document, "hidden", { configurable: true, value: !shows });
        document.dispatchEvent(new Event("visibilitychange"));
      }, yes);
      await show(false);
      await tab.clock.fastForward(61_000);
      is("hidden for a minute: it lets go", await closed(tab, 0));
      await tab.clock.fastForward(3_600_000);
      await show(true);
      await tab.clock.fastForward(3000);
      await watching(tab, 2);
      await drawn(tab, 5);
      await done("hidden", tab);
    },

    async paused() {
      for (const [theme, width] of [["dark", 1440], ["light", 700]]) {
        const tab = await open({ theme, width, browserClock: "2026-12-31T12:00:00Z" });
        await drawn(tab, 30);
        // The mouse starts the four hours over. No line came in those three either, so it may connect once more: not where one
        // was still on its way.
        for (const turn of [0, 1]) {
          await tab.mouse.move(300 + turn, 300);
          await tab.clock.fastForward(3 * 3_600_000);
          await tab.clock.fastForward(10_000);
          await tab.waitForFunction(() => webSdr.when.state === "watching");
          await drawn(tab, 30);
        }
        await tab.clock.fastForward(4 * 3_600_000);
        await says(tab, "Paused, since nobody has used this page for 4 hours.");
        const before = tab.sockets.length;
        is("paused: it let go", await closed(tab, before - 1));
        is("paused: the last picture stays, dimmed", await dimmed(tab), [true, true]);
        await fits(tab, `paused, ${width}`, width);
        if (shots) await tab.screenshot({ path: `${shots}/paused-${theme}.png` });
        await tab.getByRole("button", { name: "Resume" }).press("Enter");
        await watching(tab, before + 1);
        await drawn(tab, 5);
        is("paused: the keyboard stays in the dock", await tab.evaluate(() => document.activeElement.closest(".web-sdr") !== null));
        await done(`paused, ${width}`, tab);
      }
    },

    // The browser's clock is 41 minutes off, and only the dashboard's counts.
    async rests() {
      const words = "A short break each hour lets the Web SDR return to its usual band.";
      const count = (tab) => tab.locator(".web-sdr-left").innerText().then((text) => Number(/^Back in (\d+) s$/.exec(text)?.[1]));
      for (const [theme, width] of [["dark", 1440], ["light", 700]]) {
        const tab = await open({ theme, width, past: 3, browserClock: "2026-12-31T12:44:30Z" });
        await drawn(tab, 30);
        is("break: not before its time", tab.sockets[0].closed(), false);
        await tab.clock.fastForward(await tab.evaluate(() => 301_000 - ((Date.now() + webSdr.ahead) % 3_600_000)));
        await says(tab, words);
        is("break: it lets go", await closed(tab, 0));
        const first = await count(tab);
        is("break: it says when it is back", first > 10 && first <= 80);
        is("break: and counts down", await until(async () => await count(tab) < first));
        is("break: a screen reader isn't told every second", await tab.locator(".web-sdr-say [role=status]").innerText(), words);
        is("break: no button", await tab.locator(".web-sdr-say button").isVisible(), false);
        is("break: the last picture stays, dimmed", await dimmed(tab), [true, true]);
        await fits(tab, `break, ${width}`, width, ".web-sdr-left");
        if (shots) await tab.screenshot({ path: `${shots}/break-${theme}.png` });
        await tab.clock.fastForward(80_000);
        await watching(tab, 2);
        await drawn(tab, 5);
        await done(`break, ${width}`, tab);
      }
      const late = await open({ past: 5.02, browserClock: "2026-12-31T12:44:30Z" });
      await says(late, words);
      is("opened in the break: it waits", late.sockets.length, 0);
      await late.clock.fastForward(80_000);
      await watching(late, 1);
      await drawn(late, 5);
      await done("opened in the break", late);
    },

    // A phone: a link above the map, and its page. Nothing connects before, and nothing is left after.
    async phone(sizes = [["dark", 390, 844], ["light", 360, 640], ["dark", 844, 390], ["light", 667, 375], ["dark", 568, 320]]) {
      for (const [theme, width, height] of sizes) {
        const what = `phone, ${width}x${height}`;
        const tab = await open({ theme, width, height, phone: true, sound: true, before: given([[SIMPLEX, "Simplex"]]) });
        const [link, view] = [tab.locator(".web-sdr-link"), tab.locator(".web-sdr-page")];
        await link.waitFor();
        const top = await box(tab, ".web-sdr-link");
        is(`${what}: a link above the map`, [top.bottom <= (await box(tab, "main.layout")).top, top.bottom - top.top >= 44, top.left >= 0, top.right <= width], [true, true, true, true]);
        is(`${what}: no dock, and nothing is connected`, [await showing(tab), tab.sockets.length, await tab.evaluate(() => webSdr.when.state)], [[], 0, "off"]);
        if (shots) await tab.screenshot({ path: `${shots}/phone-link-${width}.png` });
        await tab.waitForFunction(() => { scrollTo(0, 40); return scrollY === 40 && state.nodes.size; }); // once it is long enough
        await link.tap();
        const scrolled = await tab.evaluate(() => webSdrPhone.top); // 40, unless the page got shorter for a moment just then
        await reads(tab, "VHF 2 m");
        await drawnDown(tab, 12);
        is(`${what}: one connection`, tab.sockets.length, 1);
        await tidyPage(tab, what, width, height);
        is(`${what}: the repeaters`, await listed(tab), ["Valley 146.940", "Ridge Hill 147.300", "Simplex 146.520", "Not in this band: Mesa Peak"]);
        is(`${what}: what it says`, [await nowDown(tab), await band(tab, ".web-sdr-page .web-sdr-band")], ["Tap a name or the waterfall to listen", "VHF 2 m 145.7–148.1 MHz"]);
        is(`${what}: a signal is at its frequency`, await until(() => tab.evaluate(() => { // the steady carrier at 147.660
          const canvas = document.querySelector(".web-sdr-page canvas");
          const at = ((147.66 - 145.7) / 2.4) * canvas.height;
          const light = (y) => canvas.getContext("2d").getImageData(8, Math.round(y), 1, 1).data[1];
          const most = Math.max(...[-3, -2, -1, 0, 1, 2, 3].map((off) => light(at + off)));
          return most > light(at - 15) + 20 && most > light(at + 15) + 20;
        })));
        if (shots) await tab.screenshot({ path: `${shots}/phone-${width}.png` });
        is(`${what}: before a tap the page hasn't asked for sound`, await tab.evaluate(() => window.soundTaps.length), 0);
        await view.getByRole("button", { name: "Ridge Hill" }).tap();
        await does(tab, "on");
        is(`${what}: a tap on a name listens`, [await nowDown(tab), sent(tab), await view.getByRole("button", { name: "Ridge Hill" }).getAttribute("aria-current")], ["🔊 Ridge Hill 147.300 FM", tunes(400_000), "true"]);
        is(`${what}: with a mode menu and a squelch, and no volume`, [await view.getByRole("combobox", { name: "Mode" }).isVisible(), await view.getByRole("slider", { name: "Squelch" }).isVisible(), await view.getByRole("slider", { name: "Volume" }).count(), await tab.evaluate(() => webSdr.listen.volume)], [true, true, 0, 1]);
        await tidyPage(tab, `${what}, listening`, width, height);
        const [x, y] = await down(tab, SIMPLEX); // a pixel is up to 8 kHz here, so it is the bookmark that makes it exact
        await tab.touchscreen.tap(x, y + 10);
        is(`${what}: a tap on the waterfall listens there`, [await plays(tab), await nowDown(tab)], [true, "🔊 Simplex 146.520 FM"]);
        if (shots) await tab.screenshot({ path: `${shots}/phone-listening-${width}.png` });

        // Turned, it is still a phone.
        await tab.evaluate(() => { window.states = []; const { stop } = webSdr.when; webSdr.when.stop = () => { window.states.push("stopped"); stop(); }; });
        await tab.setViewportSize({ width: height, height: width });
        await tab.waitForFunction(() => { const canvas = document.querySelector(".web-sdr-page canvas"); return canvas.width === canvas.clientWidth && canvas.height === Math.round(canvas.clientHeight * devicePixelRatio); });
        await tidyPage(tab, `${what}, turned`, height, width);
        is(`${what}: turned, it plays on`, [await nowDown(tab), await tab.evaluate(() => window.states), tab.sockets.length, tab.sockets[0].closed(), await plays(tab)], ["🔊 Simplex 146.520 FM", [], 1, false, true]);
        await tab.setViewportSize({ width, height });

        await tab.goBack();
        is(`${what}: Back ends it`, [await closed(tab, 0), await tab.evaluate(() => [webSdr.listen.state, webSdr.when.state])], [true, ["off", "off"]]);
        is(`${what}: and is the dashboard as it was`, [await view.count(), await link.isVisible(), new URL(tab.url()).search, await tab.evaluate(() => [scrollY, document.activeElement.className])], [0, true, "", [scrolled, "web-sdr-link"]]);
        is(`${what}: silent`, (await heard(tab)).loud, 0);
        await link.tap();
        await until(() => tab.sockets.length === 2);
        await reads(tab, "VHF 2 m");
        is(`${what}: opened again, nothing plays`, [await tab.evaluate(() => webSdr.listen.state), sent(tab)], ["off", []]);
        const entries = await tab.evaluate(() => history.length);
        await view.getByRole("link", { name: "Dashboard" }).tap();
        is(`${what}: its own way back does the same`, [await closed(tab, 1), await until(async () => await view.count() === 0), new URL(tab.url()).search, await tab.evaluate(() => history.length)], [true, true, "", entries]);
        await done(what, tab);
      }
    },

    // Who talks, on the phone's page.
    async phonecalls() {
      for (const [theme, width, height] of [["dark", 390, 844], ["light", 360, 640], ["dark", 568, 320], ["light", 844, 390]]) {
        const what = `calls on a phone, ${width}x${height}`;
        const talk = talks();
        const tab = await open({ theme, width, height, phone: true, fake: talk.fake });
        const view = tab.locator(".web-sdr-page");
        await tab.locator(".web-sdr-link").tap();
        await drawnDown(tab, 5);
        await view.getByRole("button", { name: "Ridge Hill" }).tap();
        await does(tab, "on");
        const fm = [await box(tab, ".web-sdr-page .web-sdr-foot"), await box(tab, ".web-sdr-page .web-sdr-fall")];
        await view.getByRole("combobox", { name: "Mode" }).selectOption("DMR");
        await does(tab, "on");
        is(`${what}: a digital mode moves nothing`, [await box(tab, ".web-sdr-page .web-sdr-foot"), await box(tab, ".web-sdr-page .web-sdr-fall")], fm);
        is(`${what}: who talks has the squelch's place`, [await view.locator(".web-sdr-squelch").isVisible(), await view.locator(".web-sdr-calls").isVisible()], [false, true]);
        const before = await places(tab, ".web-sdr-page");
        is(`${what}: two at once, as text`, [await talk.shows(tab, 2, PAT, LONG), await lines(tab), await view.locator(".web-sdr-calls :is(b, img)").count()], [true, ["Slot 1 N0APP Pat TG 64999", "Slot 2 N0XKD <b>Robin</b><img src=x> TG 64999"], 0]);
        is(`${what}: as they come nothing moves`, await places(tab, ".web-sdr-page"), before);
        is(`${what}: both are in sight, and only a name is cut off`, await view.locator(".web-sdr-call").evaluateAll((all) => all.map((line) => {
          const { left, right, top, bottom } = line.getBoundingClientRect();
          const [to, who] = [line.querySelector(".web-sdr-call-to"), line.querySelector(".web-sdr-call-who")];
          return left >= 0 && right <= innerWidth && top >= 0 && bottom <= innerHeight && to.scrollWidth <= to.clientWidth + 1 && who.clientWidth >= 60;
        })), [true, true]);
        await tidyPage(tab, `${what}, two talk`, width, height);
        if (shots) await tab.screenshot({ path: `${shots}/phone-calls-${width}.png` });
        await talk.shows(tab, 0, { protocol: "DMR" });
        is(`${what}: as they go nothing moves`, await places(tab, ".web-sdr-page"), before);
        await talk.shows(tab, 2, PAT, LONG);
        await view.locator(".web-sdr-play").tap();
        await tab.waitForFunction(() => webSdr.listen.state === "off" && !webSdr.frame);
        is(`${what}: Stop clears them`, await lines(tab), []);
        talk.end();
        await done(what, tab);
      }
    },

    // The page's address, a window that is no phone any more, and who gets what.
    async phoneleaves() {
      const tab = await open({ width: 390, height: 844, phone: true });
      const view = tab.locator(".web-sdr-page");
      await tab.locator(".web-sdr-link").tap();
      await reads(tab, "VHF");
      await tab.reload();
      await reads(tab, "VHF");
      is("phone: a reload keeps it open", [tab.sockets.length, await tab.evaluate(() => webSdr.listen.state)], [2, "off"]);
      await view.getByRole("button", { name: "Valley" }).tap();
      await does(tab, "on");
      const auto = () => tab.evaluate(() => webSdr.listen.squelch.auto);
      await view.getByRole("slider", { name: "Squelch" }).press("Home");
      is("phone: the squelch, set by hand", await auto(), false);
      await tab.goBack();
      is("phone: with the page that ends too", [await until(async () => await view.count() === 0), await auto()], [true, true]);
      await tab.locator(".web-sdr-link").tap();
      await until(() => tab.sockets.length === 3);
      await reads(tab, "VHF");
      await view.getByRole("button", { name: "Valley" }).tap();
      await does(tab, "on");
      await tab.setViewportSize({ width: 800, height: 900 });
      is("unfolded to a tablet: everything ends", [await closed(tab, 2), await tab.evaluate(() => webSdr.listen.state), await view.count()], [true, "off", 0]);
      await watching(tab, 4);
      is("and the dock is there", [await showing(tab), await until(() => new URL(tab.url()).search === ""), await tab.evaluate(() => webSdr.listen.volume)], [["web-sdr"], true, 0.7]);
      await drawn(tab, 5);
      await tab.setViewportSize({ width: 390, height: 844 });
      is("and folded again, the link", [await closed(tab, 3), await tab.locator(".web-sdr-link").isVisible(), await view.count()], [true, true, 0]);
      await done("phone, unfolded", tab);

      const straight = await open({ width: 390, height: 844, phone: true, path: "/?view=web-sdr#1990" });
      await reads(straight, "VHF");
      await straight.locator(".web-sdr-page .page-back").tap();
      is("opened by its address: the way back is the dashboard", [await closed(straight, 0), await straight.locator(".web-sdr-link").isVisible(), straight.url()], [true, true, `${site}/#1990`]);
      await done("phone, by its address", straight);

      const desk = await open({ path: "/?view=web-sdr" });
      await named(desk, "VHF");
      is("its address on a desktop: the dock", [await showing(desk), await desk.locator(".web-sdr-page").count(), new URL(desk.url()).search, desk.sockets.length], [["web-sdr"], 0, "", 1]);
      await done("phone's address on a desktop", desk);

      const visitor = await open({ width: 390, height: 844, phone: true, login: false });
      await visitor.locator(".web-sdr-link").tap();
      await reads(visitor, "VHF");
      is("a visitor: the page, without the link to the Web SDR's own", await visitor.getByRole("link", { name: "Web SDR's page" }).count(), 0);
      await done("phone, a visitor", visitor);

      // A phone finds its width while the page still loads, which js/stats-fold.js hears of before js/app.js is there.
      const slow = await open({ width: 980, height: 844, phone: true, before: (one) => one.route("**/js/app.js*", async (route) => {
        await one.waitForFunction(() => typeof statsFoldPaint === "function" && typeof webSdrPhoneWire === "function");
        await one.setViewportSize({ width: 390, height: 844 });
        await one.evaluate(() => new Promise((next) => { requestAnimationFrame(() => requestAnimationFrame(next)); }));
        await route.continue();
      }) });
      await slow.locator(".web-sdr-link").waitFor();
      await done("phone, whose width comes late", slow);

      // Whoever may not have the Web SDR, as a login that is needed or has ended.
      let may = false;
      const none = await open({ width: 390, height: 844, phone: true, path: "/?view=web-sdr", before: (one) => one.route("**/api/bootstrap", async (route) => {
        const reply = await route.fetch();
        const boot = await reply.json();
        if (!may) delete boot.web_sdr;
        await route.fulfill({ response: reply, json: boot });
      }) });
      await none.waitForFunction(() => state.nodes.size);
      is("without a Web SDR: the dashboard, and no hint", await none.evaluate(() => [document.querySelectorAll("[class*=web-sdr]").length, document.querySelector("main.layout").checkVisibility()]), [0, true]);
      may = true;
      await none.reload();
      await reads(none, "VHF");
      await none.locator(".web-sdr-page").getByRole("button", { name: "Valley" }).tap();
      await does(none, "on");
      await none.evaluate(() => webSdrEnd());
      is("the login ends: nothing of it is left", [await closed(none, 0), await none.evaluate(() => [webSdr.listen.state, webSdr.player.runs, document.querySelectorAll("[class*=web-sdr]").length, document.querySelector("main.layout").checkVisibility()])], [true, ["off", false, 0, true]]);
      await none.setViewportSize({ width: 844, height: 390 });
      await none.setViewportSize({ width: 1000, height: 900 });
      is("nor does it come back", none.sockets.length, 1);
      await done("phone, without", none);
    },

    // The list with bookmarks, up to 200, and a finger that scrolls.
    async phonelist() {
      const few = [[146.52, "Simplex calling"], [146.5402, "Sideband", "usb"], [146.9405, "Hidden by Valley"], [147.4, "Fusion", "ysf"], [147.6, "Broadcast", "wfm"], [148.095, "A name as long as they are allowed to be"], [447.5, "Another band"]];
      const many = Array.from({ length: 200 }, (_, index) => [145.701 + index * 0.012, `Channel ${index}`]);
      const without = (socket) => {
        const server = socket.connectToServer();
        server.onMessage((message) => {
          if (typeof message !== "string" || !message.startsWith('{"type": "modes"')) return socket.send(message);
          const modes = JSON.parse(message);
          modes.value = modes.value.filter(({ modulation }) => modulation !== "ysf");
          return socket.send(JSON.stringify(modes));
        });
      };
      for (const [theme, width, height] of [["dark", 390, 844], ["light", 667, 375]]) {
        const what = `phone's list, ${width}`;
        const tab = await open({ theme, width, height, phone: true, before: given(few), fake: without });
        await tab.locator(".web-sdr-link").tap();
        await tab.locator('.web-sdr-page .web-sdr-book[aria-disabled="true"]', { hasText: "Fusion" }).waitFor();
        await drawnDown(tab, 5);
        is(`${what}: the repeaters first`, await listed(tab), ["Valley 146.940", "Ridge Hill 147.300", "Simplex calling 146.520", "Sideband 146.5402 USB", "Fusion 147.400 YSF The Web SDR has no YSF", "Broadcast 147.600 WFM This page can't play WFM",
          "A name as long as they are allowed to be 148.095", "Not in this band: Mesa Peak"]);
        await tidyPage(tab, what, width, height);
        const book = (name) => tab.locator(".web-sdr-page").getByRole("button", { name });
        await book("Sideband").tap();
        await does(tab, "on");
        is(`${what}: one plays in its own mode`, [await nowDown(tab), sent(tab)[1].mod], ["🔊 Sideband 146.5402 USB", "usb"]);
        const before = sent(tab).length;
        await book("Fusion").tap({ force: true });
        is(`${what}: one it can't play doesn't try`, [await nowDown(tab), sent(tab).length], ["🔊 Sideband 146.5402 USB", before]);
        if (shots) await tab.screenshot({ path: `${shots}/phone-list-${width}.png` });
        await book("Simplex calling").press("ArrowDown");
        is(`${what}: the arrows go from one to the next`, await tab.evaluate(() => document.activeElement.dataset.frequency), "146540200");
        await done(what, tab);
      }
      const tab = await open({ width: 360, height: 640, phone: true, before: given(many) });
      await tab.locator(".web-sdr-link").tap();
      await reads(tab, "VHF");
      await drawnDown(tab, 5);
      await tidyPage(tab, "200 bookmarks on a phone", 360, 640);
      is("200 bookmarks on a phone: all there", await tab.locator(".web-sdr-page .web-sdr-book").count(), 200);
      if (shots) await tab.screenshot({ path: `${shots}/phone-list-200.png` });
      await tab.locator(".web-sdr-page .web-sdr-book").nth(150).tap();
      await does(tab, "on");
      const scrolled = () => tab.locator(".web-sdr-list").evaluate((list) => list.scrollTop);
      const far = await scrolled();
      await tab.waitForTimeout(500);
      is("200 bookmarks on a phone: the list stays where it is while it plays", [far > 1000, await scrolled()], [true, far]);

      // A finger that moves along the waterfall. Only Chromium has one that an automated browser can move.
      const tuned = await tab.evaluate(() => webSdr.listen.tuned.frequency);
      const [x, y] = await down(tab, 146.9);
      if (browser.browserType().name() === "chromium") {
        const devtools = await tab.context().newCDPSession(tab);
        for (const way of [-1, 1]) {
          await devtools.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x, y }] });
          for (let step = 1; step <= 8; step += 1) await devtools.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x, y: y + way * step * 12 }] });
          await devtools.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
        }
      } else {
        await tab.locator(".web-sdr-page .web-sdr-tuner").evaluate((element, [clientX, clientY]) => {
          const send = (type, off) => element.dispatchEvent(new PointerEvent(type, { pointerType: "touch", pointerId: 9, isPrimary: true, bubbles: true, clientX, clientY: clientY + off }));
          send("pointerdown", 0);
          for (let step = 1; step <= 8; step += 1) send("pointermove", step * 12);
          send("pointerup", 96);
          send("pointerleave", 96);
        }, [x, y]);
      }
      await tab.waitForTimeout(400);
      is("a scroll that begins on the waterfall doesn't tune", await tab.evaluate(() => [webSdr.listen.tuned.frequency, document.querySelector(".web-sdr-page .web-sdr-aim").hidden]), [tuned, true]);
      await tab.touchscreen.tap(x, y);
      is("and a tap does", await until(() => tab.evaluate((before) => webSdr.listen.tuned.frequency !== before, tuned)));
      await done("200 bookmarks on a phone", tab);
    },

    // What the page says when there is nothing to show.
    async phonestates() {
      const refuse = (reason) => (socket) => socket.onMessage(() => {
        socket.send("CLIENT DE SERVER server=openwebrx version=v1.2.135");
        socket.send(JSON.stringify({ type: "backoff", reason }));
        socket.close();
      });
      const cases = [["banned", refuse("Client address banned"), "The Web SDR isn't accepting connections from your address right now."], ["unreachable", (socket) => socket.close(), "The Web SDR can't be reached."]];
      for (const [theme, width, height] of [["dark", 360, 640], ["light", 667, 375]]) {
        for (const [name, fake, words] of cases) {
          const what = `phone, ${name}, ${width}`;
          let works = false;
          const tab = await open({ theme, width, height, phone: true, fake: (socket) => (works ? socket.connectToServer() : fake(socket)) });
          await tab.locator(".web-sdr-link").tap();
          await saysDown(tab, words);
          const view = tab.locator(".web-sdr-page");
          is(`${what}: no list yet, and no headings`, [await listed(tab), await view.locator("h3:visible").count()], [[], 0]);
          is(`${what}: Check the setup`, await view.getByRole("link", { name: "Check the setup" }).isVisible(), name === "unreachable");
          await tidyPage(tab, what, width, height);
          if (shots) await tab.screenshot({ path: `${shots}/phone-${name}-${width}.png` });
          works = true;
          await view.getByRole("button", { name: "Try now" }).tap();
          await saysDown(tab, "");
          await drawnDown(tab, 5);
          await done(what, tab);
        }
      }
      const rest = await open({ width: 390, height: 844, phone: true, past: 3, browserClock: "2026-12-31T12:44:30Z" });
      await rest.locator(".web-sdr-link").tap();
      await drawnDown(rest, 30);
      await rest.clock.fastForward(await rest.evaluate(() => 301_000 - ((Date.now() + webSdr.ahead) % 3_600_000)));
      await saysDown(rest, "A short break each hour lets the Web SDR return to its usual band.");
      is("phone, the break: it lets go and counts down, over the last picture", [await closed(rest, 0), /^Back in \d+ s$/.test(await rest.locator(".web-sdr-page .web-sdr-left").innerText()),
        await rest.evaluate(() => Number(getComputedStyle(document.querySelector(".web-sdr-page canvas")).opacity) < 0.5)], [true, true, true]);
      if (shots) await rest.screenshot({ path: `${shots}/phone-break.png` });
      await rest.locator(".web-sdr-page").getByRole("button", { name: "Ridge Hill" }).tap();
      await watching(rest, 2);
      await does(rest, "on");
      is("phone, the break: a tap on a repeater listens all the same", await nowDown(rest), "🔊 Ridge Hill 147.300 FM");
      await done("phone, the break", rest);
    },

    // The login ends where it takes one to have the Web SDR, while unsaved work holds off the page's reload.
    async expires() {
      for (const keeps of [false, true]) {
        const what = keeps ? "login ended, for everyone" : "login ended";
        let ended = false;
        const tab = await open({ before: (one) => one.route("**/api/bootstrap", async (route) => {
          const reply = await route.fetch();
          const boot = await reply.json();
          if (ended && !keeps) delete boot.web_sdr;
          await route.fulfill({ response: reply, json: boot });
        }) });
        await drawn(tab, 5);
        await mark(tab, "Ridge Hill").click();
        await does(tab, "on");
        await tab.locator("#account-menu-label").click();
        await tab.locator("#account-btn").click();
        await tab.locator("#account-dialog input").first().pressSequentially("unsaved");
        ended = true;
        await tab.context().request.post(`${site}/api/logout`, { data: {} });
        await tab.locator(".login-expired-note").waitFor();
        if (keeps) {
          is(`${what}: the dock stays`, await showing(tab), ["web-sdr"]);
        } else {
          is(`${what}: it lets go`, await closed(tab, 0));
          is(`${what}: and plays nothing`, await tab.evaluate(() => [webSdr.listen.state, webSdr.player.runs]), ["off", false]);
          is(`${what}: nothing of it is left`, await tab.evaluate(() => [document.querySelectorAll("[class^=web-sdr]").length, "webSdr" in document.documentElement.dataset,
            getComputedStyle(document.body).paddingBottom, "web_sdr" in state.boot]), [0, false, "0px", false]);
          await tab.setViewportSize({ width: 600, height: 900 });
          await tab.setViewportSize({ width: 1440, height: 900 });
          is(`${what}: nor does it come back`, [await showing(tab), tab.sockets.length], [[], 1]);
          if (shots) await tab.screenshot({ path: `${shots}/login-ended.png` });
        }
        // What only a logged-in page may ask for, and the live connection that was ended.
        tab.trouble = tab.trouble.filter((text) => !/status of 40[13]|^WebSocket connection to/.test(text));
        await done(what, tab);
      }
    },

    async busy() {
      const words = "The Web SDR is busy. Click a repeater to listen.";
      const tabs = [];
      for (const [theme, width] of [["dark", 1440], ["light", 700]]) tabs.push(await open({ theme, width, browserClock: "2026-12-31T12:00:00Z" }));
      const [first, second] = tabs;
      for (const tab of tabs) await drawn(tab, 30);
      try {
        await press("busy"); // 17 of 20 places are taken now, and with one page less 16
        await first.waitForFunction(() => webSdr.when.link.places.taken === 17);
        is("busy: nobody leaves at once", tabs.map((tab) => tab.sockets[0].closed()), [false, false]);
        await first.clock.fastForward(100_000);
        await says(first, words);
        is("busy: it lets go", await closed(first, 0));
        is("busy: the last picture stays, dimmed", await dimmed(first), [true, true]);
        await second.clock.fastForward(100_000);
        await says(second, words);
        for (const [tab, width] of [[first, 1440], [second, 700]]) {
          await fits(tab, `busy, ${width}`, width);
          if (shots) await tab.screenshot({ path: `${shots}/busy-${width}.png` });
        }
        await first.clock.fastForward(400_000);
        is("busy: it looks again, and is gone again", await until(() => first.sockets.length === 2) && await closed(first, 1));
        is("busy: and says the same", await first.locator(".web-sdr-say span").innerText(), words);
        await press("start");
        await first.clock.fastForward(400_000);
        await watching(first, 3);
        await drawn(first, 5);
        await press("busy"); // still as busy for the other one, whom a click gets in all the same
        await mark(second, "Ridge Hill").click();
        await watching(second, 2);
        await does(second, "on");
        is("busy: a click on a repeater listens", await now(second), "🔊 Ridge Hill 147.300 FM");
        for (let turn = 0; turn < 12; turn += 1) { // with a picture all along, or it would connect again
          await second.clock.fastForward(9000);
          await second.waitForTimeout(250);
        }
        is("busy: and keeps its place", [second.sockets.length, second.sockets[1].closed()], [2, false]);
      } finally {
        await press("start");
      }
      for (const tab of tabs) await done("busy", tab);
    },

    // A tab nobody sees gets no frames from its browser. Here they are held back, since an automated browser shows every tab.
    async frames() {
      const tab = await open({ scale: 2 });
      await named(tab, "VHF");
      await drawn(tab, 5);
      const found = await tab.evaluate(async () => {
        const [ask, add, canvas] = [window.requestAnimationFrame, webSdr.picture.add, document.querySelector(".web-sdr canvas")];
        const put = CanvasRenderingContext2D.prototype.putImageData;
        const held = [];
        let draws = 0;
        let lines = 0;
        window.requestAnimationFrame = (act) => { held.push(act); return held.length; };
        webSdr.picture.add = (...given) => { lines += 1; add(...given); };
        const wait = (count) => new Promise((next) => { const look = setInterval(() => { if (lines >= count) { clearInterval(look); next(); } }, 10); });
        await wait(3); // a frame asked for before is drawn meanwhile
        const before = canvas.toDataURL();
        await wait(12);
        const same = canvas.toDataURL() === before;
        window.requestAnimationFrame = ask;
        CanvasRenderingContext2D.prototype.putImageData = function count(...given) { draws += 1; put.apply(this, given); };
        for (const act of held) act(0);
        CanvasRenderingContext2D.prototype.putImageData = put;
        return { same, drawn: canvas.toDataURL() !== before, draws, width: canvas.width, height: canvas.height === canvas.clientHeight };
      });
      is("it draws only in the browser's frames, all that waited at once", found, { same: true, drawn: true, draws: 1, width: 2880, height: true });
      await done("frames", tab);
    },
  };

  const run = async (name) => {
    const began = Date.now();
    try {
      await parts[name]();
    } catch (error) {
      failed.push(`${name}: ${String(error.message).split("\n")[0]}`);
    }
    took.push(`${name} ${Math.round((Date.now() - began) / 1000)} s`);
  };
  const tidy = async () => { // after a part that gave up
    for (const context of browser.contexts()) if (context !== page.context()) await context.close();
  };
  const took = [];
  // These change the made-up Web SDR for everyone, so each has it to itself. The others run side by side, a few at a time:
  // more would leave it busy.
  const wanted = Object.keys(parts).filter((name) => !only.length || only.includes(name));
  const alone = ["band", "pressed", "radios", "own", "busy", "listed", "copies"].filter((name) => wanted.includes(name));
  const longest = ["room", "small", "states", "listens", "hushed", "squelches", "phone", "calls"]; // first, so that none of them is left over
  const together = wanted.filter((name) => !alone.includes(name)).sort((a, b) => longest.includes(b) - longest.includes(a));
  await Promise.all([1, 2, 3].map(async () => { while (together.length) await run(together.shift()); }));
  await tidy();
  for (const name of alone) {
    await run(name);
    await tidy();
  }
  return { code: failed.length ? 1 : 0, lines: [...failed, `${count} checks, ${failed.length} failed`, took.join(", ")] };
}
