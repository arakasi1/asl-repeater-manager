// Opens the dashboard of a running hub demo in several windows and holds the Web SDR dock to what it has to do there: what
// tools/web-sdr-check.sh runs in the browser, through playwright-cli's run-code. Returns the script's exit code and what
// it prints. What the dock works out without a page is tested in tests/test_web_sdr_page.py.

async function checkWebSdr(page, { port, shots, user }) {
  const site = `http://127.0.0.1:${port}`;
  const browser = page.context().browser();
  const LIMIT = 15_000; // ms: only how long to wait before calling something broken
  const failed = [];
  let count = 0;
  const is = (what, got, want = true) => {
    count += 1;
    if (JSON.stringify(got) !== JSON.stringify(want)) failed.push(`${what}: got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`);
  };

  // A window of its own on the dashboard. `sockets` has each connection to the Web SDR, with what the page sent on it.
  async function open({ width = 1440, height = 900, theme = "dark", path = "/", stored = null, motion = "no-preference", fake = null, before = null, scale = 1 } = {}) {
    const context = await browser.newContext({ viewport: { width, height }, reducedMotion: motion, deviceScaleFactor: scale });
    await context.request.post(`${site}/api/login`, { data: { username: user, password: "demo-password" } });
    await context.addInitScript(([id, choice]) => {
      localStorage.setItem("asl-rm-theme", id);
      if (choice && !localStorage.getItem("asl-rm-web-sdr-dock")) localStorage.setItem("asl-rm-web-sdr-dock", JSON.stringify(choice));
    }, [theme, stored]);
    const tab = await context.newPage();
    tab.setDefaultTimeout(LIMIT);
    tab.sockets = [];
    tab.trouble = [];
    // WebKit calls a request of the dashboard's that a reload here cut off an error.
    const cut = /\/api\/.* due to access control checks\.$/;
    tab.on("console", (message) => { if (message.type() === "error" && !cut.test(message.text())) tab.trouble.push(message.text()); });
    tab.on("pageerror", (error) => tab.trouble.push(String(error)));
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
  // Rows at the top of the picture that aren't empty, as the page's colors say.
  const drawn = (tab, rows) => tab.waitForFunction((least) => {
    const canvas = document.querySelector(".web-sdr canvas");
    return canvas?.height > least && canvas.getContext("2d").getImageData(5, least, 1, 1).data[2] > 30;
  }, rows);
  const box = (tab, selector) => tab.locator(selector).evaluate((element) => {
    const { top, bottom, left, right } = element.getBoundingClientRect();
    return { top, bottom, left, right };
  });
  const showing = (tab) => tab.evaluate(() => [...document.querySelectorAll(".web-sdr, .web-sdr-tab")]
    .filter((element) => element.checkVisibility({ visibilityProperty: true })).map((element) => (element.matches("button") ? "web-sdr-tab" : "web-sdr")));

  const parts = {
    // It opens by itself, and shows what is there.
    async opens() {
      for (const theme of ["dark", "light"]) {
        const tab = await open({ theme });
        await named(tab, "VHF 2 m");
        await drawn(tab, 60);
        is("range", await tab.locator(".web-sdr-band").innerText(), "VHF 2 m 145.7–148.1 MHz");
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
    async room() {
      for (const [width, height] of [[1440, 900], [1440, 1200], [1440, 620], [1024, 700], [820, 1180], [641, 481]]) {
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

    // Where there is none, and so no connection.
    async absent() {
      for (const [what, options] of [["phone", { width: 390, height: 844 }], ["small phone", { width: 360, height: 740 }], ["phone, sideways", { width: 844, height: 390 }],
        ["Admin", { path: "/?view=admin" }], ["History", { path: "/?view=history" }], ["the pop-out map", { path: "/?view=map" }]]) {
        const tab = await open(options);
        await tab.waitForLoadState("networkidle").catch(() => {}); // the dashboard's own socket doesn't count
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
      is("the range follows", await tab.locator(".web-sdr-band").innerText(), "VHF 70 cm 442.976–445.024 MHz");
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

    // Repeaters close together, and at the band's ends.
    async crowd() {
      const near = { "Summit": "147.320", "Cedar Mesa": "147.340 MHz", "Low end": "145.701", "A long name at the high end": "148.095", "Shares one": "146.94" };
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
        is(`crowd, ${width}`, found, { titles: ["Low end 145.701", "Valley, Shares one 146.940", "Ridge Hill 147.300", "Summit 147.320", "Cedar Mesa 147.340", "A long name at the high end 148.095"], apart: true, lines: true });
        if (shots) await tab.screenshot({ path: `${shots}/crowd-${width}.png` });
        await done(`crowd, ${width}`, tab);
      }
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

  const names = Object.keys(parts);
  for (const name of names) {
    try {
      await parts[name]();
    } catch (error) {
      failed.push(`${name}: ${String(error.message).split("\n")[0]}`);
      for (const context of browser.contexts()) if (context !== page.context()) await context.close();
    }
  }
  return { code: failed.length ? 1 : 0, lines: [...failed, `${count} checks, ${failed.length} failed`] };
}
