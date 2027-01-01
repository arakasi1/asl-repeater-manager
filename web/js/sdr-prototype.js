// PROTOTYPE, never merge (#384, map #379). The question: what do the Web SDR's drawer and the phone's link look like?
// Three layouts on the real dashboard, by ?variant=A|B|C; every state by ?sdr=<state>; the phone's two links by
// ?phone=view|own. The pink bar switches them; ← and → change the layout. Nothing connects anywhere and there is no
// sound: the waterfall is made up, but a repeater's signal shows while the demo's repeater transmits.
"use strict";
{
  const VARIANTS = { A: "Dock at the bottom", B: "Strip above the map", C: "Panel beside the map" };
  const STATES = {
    watch: "Watching", listen: "Listening: repeater", free: "Listening: other frequency", dmr: "Listening: DMR", ysf: "Listening: YSF", other: "Another band",
    moved: "Band changed, audio stopped", break: "Hourly break", paused: "Paused after 4 h", full: "Full",
    down: "Can't be reached", connecting: "Connecting",
  };
  const BANDS = { "2 m": [145.2, 147.6], "70 cm": [447.4, 449.8] };
  // What a Web SDR sends as its bookmarks: a name, a frequency and a mode. All made up.
  const BOOKMARKS = [
    [145.23, "N0PKT packet", "fm"], [145.37, "N0AAB Cedar", "fm"], [145.49, "N0AAC", "fm"], [145.55, "Simplex", "fm"],
    [146.46, "Simplex", "fm"], [146.52, "FM calling", "fm"], [146.55, "Simplex", "fm"], [146.58, "Simplex", "fm"],
    [146.64, "N0AAD Summit", "fm"], [146.7, "N0AAE", "fm"], [146.82, "N0AAF Juniper", "fm"], [147.0, "N0YSF Bluff", "ysf"],
    [147.06, "N0AAG", "fm"], [147.18, "N0DMR Ridge", "dmr"], [147.42, "Simplex", "fm"], [147.54, "N0HOT hotspot", "dmr"],
    [447.5, "N0AAH", "fm"], [447.675, "N0DMR West", "dmr"], [448.15, "N0YSF Mesa", "ysf"], [448.9, "N0AAJ", "fm"],
    [449.5, "N0AAK", "fm"], [449.75, "N0DMR South", "dmr"],
  ];
  // What the Web SDR says of a digital call, and only to whoever is tuned to it.
  const CALLS = { dmr: "N0XYZ Pat · TG 64999 · slot 2", ysf: "N0XRM · via N0YSF · DN" };
  const PHONE = matchMedia("(max-width: 640px), (max-height: 480px)");
  const BINS = 1024;
  const params = new URLSearchParams(location.search);
  const pick = (name, from, first) => (params.get(name) in from ? params.get(name) : first);
  const ui = {
    variant: pick("variant", VARIANTS, "A"), state: pick("sdr", STATES, "watch"),
    phone: pick("phone", { view: 1, own: 1 }, "view"),
    shut: false, tall: false, page: false, tuned: null, left: 20, row: null, root: null,
  };

  const el = (tag, cls, ...kids) => { const e = document.createElement(tag); if (cls) e.className = cls; e.append(...kids.filter((k) => k !== null)); return e; };
  const button = (text, act, cls = "ghost") => { const b = el("button", cls, text); b.type = "button"; b.onclick = (ev) => { ev.stopPropagation(); act(); }; return b; };
  const mhz = (f) => f.toFixed(3);
  const band = () => (["other", "moved"].includes(ui.state) ? "70 cm" : "2 m");
  const range = () => BANDS[band()];
  const place = (f) => `${((f - range()[0]) / (range()[1] - range()[0])) * 100}%`;
  const within = (f) => f > range()[0] && f < range()[1];
  const repeaters = () => (state.boot?.nodes || []).filter((n) => n.role === "repeater" && parseFloat(n.frequency))
    .map((n) => ({ id: n.id, name: n.label, f: parseFloat(n.frequency) }));
  const live = () => ["watch", "listen", "free", "dmr", "ysf", "other", "moved"].includes(ui.state);
  const bookmarks = () => BOOKMARKS.filter(([f]) => within(f)).map(([f, name, mode]) => ({ f, name, mode }));
  const same = (a, b) => Math.abs(a - b) < 0.001;
  const known = () => [...repeaters(), ...bookmarks()];
  const mode = (f) => bookmarks().find((b) => same(b.f, f))?.mode ?? "fm";
  const tunedName = () => known().find((r) => same(r.f, ui.tuned))?.name ?? "";

  function go(next) {
    ui.state = next;
    if (next === "listen") ui.tuned = repeaters().find((r) => within(r.f))?.f ?? 147.3;
    else if (next === "free") ui.tuned = 146.27;
    else if (next === "dmr") ui.tuned = 147.18;
    else if (next === "ysf") ui.tuned = 147.0;
    else ui.tuned = null;
    ui.left = 20;
    draw();
  }
  function tune(f) { ui.tuned = f; ui.state = band() === "70 cm" ? "other" : mode(f) !== "fm" ? mode(f) : tunedName() ? "listen" : "free"; draw(); }
  function stop() { ui.tuned = null; ui.state = band() === "70 cm" ? "other" : "watch"; draw(); }

  // --- the made-up band ---
  let seed = 7;
  const rand = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
  function levels(t, past) {
    const row = new Float32Array(BINS);
    for (let i = 0; i < BINS; i++) row[i] = 0.1 + 0.16 * rand() + 0.03 * Math.sin(i / 90);
    const put = (f, width, level) => {
      const c = ((f - range()[0]) / (range()[1] - range()[0])) * BINS, w = (width / (range()[1] - range()[0])) * BINS;
      for (let i = Math.max(0, Math.floor(c - 3 * w)); i < Math.min(BINS, c + 3 * w); i++) {
        row[i] = Math.max(row[i], level * Math.exp(-(((i - c) / w) ** 2)) * (0.75 + 0.35 * rand()));
      }
    };
    for (const [n, r] of repeaters().entries()) {
      const on = past ? Math.sin(t / 5 + n * 2) > 0.5 : Boolean(networkNode(r.id)?.tx ?? state.nodes.get(r.id)?.tx);
      if (on) put(r.f, 0.004 + 0.005 * Math.abs(Math.sin(t * 1.7 + n)), 1);
    }
    if (Math.sin(t / 6 + 1) > 0) put(band() === "2 m" ? 147.18 : 447.675, 0.005, 0.85);
    if (Math.sin(t / 9 + 4) > 0.2) put(band() === "2 m" ? 147.0 : 448.15, 0.005, 0.8);
    put(range()[0] + 0.8, 0.0012, 0.5); // a steady spur
    if (Math.sin(t / 23) > 0.6) put(band() === "2 m" ? 146.52 : 447.9, 0.006, 0.7);
    if (t % 11 < 0.5) put(range()[0] + 0.25, 0.006, 0.8); // a data burst
    return row;
  }
  const STOPS = [[0, 4, 6, 18], [0.25, 10, 24, 70], [0.5, 20, 120, 170], [0.75, 240, 210, 80], [1, 255, 250, 235]];
  function color(v) {
    v = Math.min(1, Math.max(0, v));
    const i = Math.max(1, STOPS.findIndex((s) => s[0] >= v)), a = STOPS[i - 1], b = STOPS[i], k = (v - a[0]) / (b[0] - a[0]);
    return [1, 2, 3].map((n) => a[n] + (b[n] - a[n]) * k);
  }
  // down: the band runs down the side and the newest line is on the left. Otherwise the newest is on top.
  function waterfall(down) {
    const box = el("div", `sdrp-fall ${down ? "down" : "across"}`), canvas = el("canvas");
    const lines = 420;
    canvas.width = down ? lines : BINS; canvas.height = down ? BINS : lines;
    const ctx = canvas.getContext("2d");
    const image = ctx.createImageData(down ? 1 : BINS, down ? BINS : 1);
    const line = (row, at) => {
      row.forEach((v, i) => { const [r, g, b] = color(v); image.data.set([r, g, b, 255], i * 4); });
      ctx.putImageData(image, down ? at : 0, down ? 0 : at);
    };
    const t0 = performance.now() / 1000;
    for (let i = 0; i < lines; i++) line(levels(t0 - i / 9, true), i);
    ui.row = () => { ctx.drawImage(canvas, down ? 1 : 0, down ? 0 : 1); line(levels(performance.now() / 1000, false), 0); };
    box.append(canvas);
    // One screen pixel for each line, so the picture isn't stretched in time.
    Object.assign(canvas.style, down ? { width: `${lines}px` } : { height: `${lines}px` });

    if (live()) {
      const at = (ev) => {
        const r = box.getBoundingClientRect(), k = down ? (ev.clientY - r.top) / r.height : (ev.clientX - r.left) / r.width;
        const f = range()[0] + k * (range()[1] - range()[0]), size = down ? r.height : r.width;
        const near = known().find((x) => (Math.abs(x.f - f) / (range()[1] - range()[0])) * size < 8);
        return { f: near?.f ?? Math.round(f / 0.005) * 0.005, near, k };
      };
      const hover = el("div", "sdrp-hover", el("span")); hover.hidden = true;
      box.onpointermove = (ev) => {
        const { f, near, k } = at(ev);
        hover.hidden = false; hover.style[down ? "top" : "left"] = place(f); hover.classList.toggle("end", k > 0.85);
        hover.firstChild.textContent = `${near ? `${near.name} ` : ""}${mhz(f)} ${mode(f).toUpperCase()}`;
      };
      box.onpointerleave = () => { hover.hidden = true; };
      box.onclick = (ev) => tune(at(ev).f);
      box.append(hover);
      if (ui.tuned) { const t = el("div", "sdrp-tuned"); t.style[down ? "top" : "left"] = place(ui.tuned); box.append(t); }
    } else {
      box.classList.add(["break", "paused"].includes(ui.state) ? "still" : "blank");
      box.append(say());
    }
    return box;
  }

  // --- words ---
  function say() {
    const text = {
      break: `Short break, so the radio can go back to its scheduled band. Back in ${ui.left} s.`,
      paused: "Paused: nobody has touched this page for 4 hours.",
      full: "The Web SDR is full. Trying again in a minute.",
      down: "The Web SDR can't be reached. Trying again in a minute.",
      connecting: "Connecting to the Web SDR…",
    }[ui.state];
    const act = { paused: ["Resume", "watch"], full: ["Try now", "connecting"], down: ["Try now", "connecting"] }[ui.state];
    return el("div", "sdrp-say", el("span", "sdrp-say-text", text), act ? button(act[0], () => go(act[1]), "") : null);
  }
  function now() {
    if (ui.tuned) return el("span", "sdrp-now on", `🔊 ${[tunedName(), mhz(ui.tuned), mode(ui.tuned).toUpperCase()].filter(Boolean).join(" ")}`, CALLS[mode(ui.tuned)] ? el("span", "sdrp-call", CALLS[mode(ui.tuned)]) : null, button("Stop", stop));
    if (ui.state === "moved") return el("span", "sdrp-now warned", "Audio stopped: the radio moved to 70 cm.");
    if (live()) return el("span", "sdrp-now sdrp-hint", "Click a repeater or the waterfall to listen");
    return el("span", "sdrp-now");
  }
  const bandName = () => (["full", "down", "connecting"].includes(ui.state) ? el("span", "sdrp-band")
    : el("span", "sdrp-band", el("b", "", band()), ` ${range().map((f) => f.toFixed(1)).join("–")}`));
  function absent() {
    const gone = repeaters().filter((r) => !within(r.f));
    return live() && gone.length ? el("span", "sdrp-absent", `Not in this band: ${gone.map((r) => r.name).join(", ")}`) : null;
  }
  function own() { const a = el("a", "", "Web SDR’s page ↗"); a.href = "#"; a.onclick = (ev) => { ev.preventDefault(); toast("Opens the Web SDR’s own page in a new tab"); }; return a; }
  function marks(side) {
    if (["full", "down", "connecting"].includes(ui.state)) return [];
    return repeaters().filter((r) => within(r.f)).map((r) => {
      const b = button("", () => tune(r.f), `sdrp-mark${ui.tuned && Math.abs(ui.tuned - r.f) < 0.001 ? " on" : ""}`);
      b.append(r.name, el("small", "", mhz(r.f))); b.disabled = !live(); b.style[side] = place(r.f); return b;
    });
  }
  // The Web SDR's bookmarks: a second, quieter row. One without room for its name is a tick; the mouse names it.
  function others() {
    if (["full", "down", "connecting"].includes(ui.state)) return [];
    const wide = innerWidth, x = (f) => ((f - range()[0]) / (range()[1] - range()[0])) * wide;
    let end = 0;
    return bookmarks().filter((b) => !repeaters().some((r) => same(r.f, b.f))).sort((a, b) => a.f - b.f).map((b) => {
      const text = b.mode === "fm" ? b.name : `${b.name} ${b.mode.toUpperCase()}`, half = text.length * 3.3 + 7;
      const room = x(b.f) - half > end + 4; if (room) end = x(b.f) + half;
      const m = button(room ? text : "", () => tune(b.f), `sdrp-other${room ? "" : " tick"}${ui.tuned && same(ui.tuned, b.f) ? " on" : ""}`);
      m.title = `${text} ${mhz(b.f)}`; m.disabled = !live(); m.style.left = place(b.f); return m;
    });
  }
  function ticks(side) {
    if (["full", "down", "connecting"].includes(ui.state)) return [];
    return [0.2, 0.6, 1, 1.4, 1.8, 2.2].map((d) => { const t = el("span", "sdrp-tick", (range()[0] + d).toFixed(1)); t.style[side] = place(range()[0] + d); return t; });
  }
  const shutter = (shut) => button(shut ? "Show" : "Hide", () => { ui.shut = !shut; if (shut) go("watch"); else { ui.tuned = null; draw(); } });
  const taller = () => button(ui.tall ? "Shorter" : "Taller", () => { ui.tall = !ui.tall; draw(); });

  // --- the three layouts ---
  function VariantA() {
    if (ui.shut) { const r = el("section", "sdrp sdrp-a shut", button("▴ Web SDR", () => { ui.shut = false; go("watch"); })); document.body.append(r); return r; }
    const root = el("section", `sdrp sdrp-a${ui.tall ? " tall" : ""}`,
      el("div", "sdrp-head", el("h2", "", "Web SDR"), bandName(), now(), absent(), el("span", "sdrp-grow"), own(), taller(), shutter(false)),
      el("div", "sdrp-scale", ...ticks("left"), ...others(), ...marks("left")), waterfall(false));
    document.body.append(root);
    return root;
  }
  function VariantB() {
    const root = el("section", `sdrp sdrp-b${ui.tall ? " tall" : ""}${ui.shut ? " shut" : ""}`);
    if (ui.shut) root.append(el("div", "sdrp-side", el("b", "", "Web SDR"), shutter(true)));
    else {
      const fall = waterfall(false); fall.append(...marks("left"));
      root.append(el("div", "sdrp-side", el("div", "", el("b", "", "Web SDR "), bandName()), now(), absent(), el("div", "sdrp-row", taller(), shutter(false))), fall);
    }
    document.querySelector("main.layout").before(root);
    return root;
  }
  const sideways = () => el("div", "sdrp-body", waterfall(true), el("div", "sdrp-list", ...ticks("top"), ...marks("top")));
  function VariantC() {
    const root = el("section", "sdrp sdrp-c panel", el("div", "sdrp-head", el("h2", "", "Web SDR"), ui.shut ? null : bandName(), el("span", "sdrp-grow"), ui.shut ? null : own(), shutter(ui.shut)));
    if (!ui.shut) root.append(sideways(), el("div", "sdrp-foot", now(), absent()));
    document.querySelector("aside.side").prepend(root);
    return root;
  }
  function PhoneLink() {
    const a = el("a", "sdrp sdrp-phone-link", el("span", "", "📻 Web SDR ", el("small", "", "see and hear the local band")), ui.phone === "own" ? "↗" : "›");
    a.href = "#";
    a.onclick = (ev) => { ev.preventDefault(); if (ui.phone === "own") toast("Opens the Web SDR’s own page in a new tab"); else { ui.page = true; go("watch"); } };
    document.querySelector("main.layout").before(a);
    return a;
  }
  function PhonePage() {
    const root = el("section", "sdrp sdrp-c sdrp-page", el("div", "sdrp-head", button("‹ Back", () => { ui.page = false; ui.tuned = null; draw(); }), el("h2", "", "Web SDR"), bandName()), sideways(), el("div", "sdrp-foot", now(), absent(), own()));
    document.body.append(root);
    return root;
  }

  // --- the prototype's bar ---
  function options(map, value, act) { const s = el("select"); for (const [k, v] of Object.entries(map)) s.append(new Option(v, k, false, k === value)); s.onchange = () => { act(s.value); s.blur(); }; return s; }
  function cycle(by) { const keys = Object.keys(VARIANTS); ui.variant = keys[(keys.indexOf(ui.variant) + by + keys.length) % keys.length]; ui.shut = false; draw(); }
  function bar() {
    const parts = PHONE.matches
      ? [options({ view: "Link: our page", own: "Link: theirs" }, ui.phone, (v) => { ui.phone = v; ui.page = false; draw(); })]
      : [button("←", () => cycle(-1)), el("b", "", `${ui.variant}: ${VARIANTS[ui.variant]}`), button("→", () => cycle(1))];
    return el("div", "sdrp-bar", ...parts, options(STATES, ui.state, (v) => { ui.shut = false; go(v); }));
  }
  addEventListener("keydown", (ev) => {
    if (PHONE.matches || ev.target.closest?.("input, textarea, select, [contenteditable], dialog")) return;
    if (ev.key === "ArrowLeft") cycle(-1); else if (ev.key === "ArrowRight") cycle(1);
  });

  function draw() {
    ui.row = null;
    document.querySelectorAll(".sdrp, .sdrp-bar").forEach((e) => e.remove());
    const url = new URL(location.href);
    url.searchParams.set("variant", ui.variant); url.searchParams.set("sdr", ui.state); url.searchParams.set("phone", ui.phone);
    history.replaceState(history.state, "", url);
    const phone = PHONE.matches;
    document.body.classList.toggle("sdrp-full", phone && ui.page);
    const root = phone ? (ui.page ? PhonePage() : PhoneLink()) : { A: VariantA, B: VariantB, C: VariantC }[ui.variant]();
    const docked = !phone && ui.variant === "A";
    document.body.classList.toggle("sdrp-docked", docked && !ui.shut);
    document.documentElement.style.setProperty("--sdrp-dock", docked ? `${root.offsetHeight}px` : "0px");
    document.body.append(bar());
  }
  PHONE.addEventListener("change", draw);
  const start = setInterval(() => {
    if (!state.boot || pageView || !state.boot.nodes?.length) return;
    clearInterval(start);
    go(ui.state);
    setInterval(() => { if (live()) ui.row?.(); }, 111);
    setInterval(() => {
      if (ui.state === "connecting") { go("watch"); return; }
      if (ui.state !== "break") return;
      ui.left -= 1;
      if (ui.left <= 0) { go("watch"); return; }
      const t = document.querySelector(".sdrp-say-text"); if (t) t.textContent = t.textContent.replace(/\d+ s\.$/, `${ui.left} s.`);
    }, 1000);
  }, 200);
}
