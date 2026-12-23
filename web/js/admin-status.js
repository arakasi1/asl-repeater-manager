// Fork feature (Admin page, arakasi1/sm-elite#298): the Status tab, the computer the dashboard runs on. It took over the
// Server tab of the System popup, for admins only as its route is; operators keep the header's figures and their panel.
//
// Loaded after js/pages.js, whose addPageTab lists it. Uses app.js's globals (api, bytesLabel, durationLabel) only when
// called.

addPageTab("admin", {
  id: "status",
  label: "Status",
  role: "admin",
  build(panel) {
    panel.append(pageEl("div", { id: "system-grid", className: "sys-grid" }));
  },
  async load(stale) {
    const info = await api("/api/system");
    if (!stale()) renderSystem(info);
  },
});

function sysCard(title, ...children) {
  const card = document.createElement("div");
  card.className = "sys-card";
  const heading = document.createElement("h3");
  heading.textContent = title;
  card.append(heading, ...children);
  return card;
}

function sysRows(pairs) {
  const list = document.createElement("dl");
  for (const [label, value] of pairs) {
    if (value === "" || value == null) continue;
    const term = document.createElement("dt");
    term.textContent = label;
    const detail = document.createElement("dd");
    detail.textContent = value;
    list.append(term, detail);
  }
  return list;
}

function usageBar(label, used, total) {
  const wrap = document.createElement("div");
  wrap.className = "usage";
  const pct = total ? Math.round((used / total) * 100) : 0;
  const text = document.createElement("div");
  text.className = "usage-text";
  text.textContent = `${label}: ${bytesLabel(used)} of ${bytesLabel(total)} (${pct}%)`;
  const bar = document.createElement("div");
  bar.className = "bar";
  const fill = document.createElement("span");
  fill.style.width = `${pct}%`;
  fill.className = pct >= 90 ? "hot" : pct >= 75 ? "warm" : "";
  bar.append(fill);
  wrap.append(text, bar);
  return wrap;
}

function renderSystem(info) {
  const grid = $("system-grid");
  const temp = info.temp_c == null ? "" : `${info.temp_c} °C / ${Math.round(info.temp_c * 9 / 5 + 32)} °F`;
  const host = sysCard("Host", sysRows([
    ["Name", info.hostname],
    ["OS", info.os],
    ["Kernel", `${info.kernel} (${info.arch})`],
    ["CPU", `${info.cpu} · ${info.cores} cores`],
    ["CPU temp", temp],
    ["Uptime", durationLabel(info.uptime)],
    ["Load", info.load.join(", ")],
  ]));
  const storage = sysCard("Memory and disk", usageBar("Memory", info.memory.used, info.memory.total));
  if (info.memory.swap_total) storage.append(usageBar("Swap", info.memory.swap_used, info.memory.swap_total));
  for (const disk of info.disks) storage.append(usageBar(disk.mount, disk.used, disk.total));
  const services = sysCard("Services");
  const serviceList = document.createElement("ul");
  serviceList.className = "services";
  for (const service of info.services) {
    const item = document.createElement("li");
    const dot = document.createElement("span");
    dot.className = `svc ${service.state === "active" ? "up" : "down"}`;
    item.append(dot, `${service.name} `, Object.assign(document.createElement("span"), { className: "muted", textContent: service.state }));
    serviceList.append(item);
  }
  services.append(serviceList);
  const network = sysCard("Network", sysRows(info.addresses.map((link) => [`${link.name} (${link.state.toLowerCase()})`, link.addrs.join(", ") || "no address"])));
  const software = sysCard("Software", sysRows(info.packages.map((pkg) => [pkg.name, pkg.version])));
  const asterisk = sysCard("Asterisk");
  const pre = document.createElement("pre");
  pre.className = "sys-pre";
  pre.textContent = [info.asterisk.version, info.asterisk.uptime].filter(Boolean).join("\n\n");
  asterisk.append(pre);
  grid.replaceChildren(host, storage, services, network, software, asterisk);
}
