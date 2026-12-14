// Fork feature (grouped key, arakasi1/sm-elite#102). On a site with node roles
// the footer key is grouped into Activity (the status colors) and Links (the
// RF in and app tags, the link classes, and any site tag with a color), and
// each item is a button that opens an explainer: a sample of every color,
// built from the page's own classes so it follows the theme, with a line on
// where it shows. The ? beside the title opens it at the top. popups.js closes
// it and sends focus back to the item that opened it. Stock sites keep the
// plain key in index.html.
//
// Loaded after network.js and before app.js; uses their globals (state, $,
// networkNode, nodeLabel, tag, classTag, tintSiteTag, rfOriginParts, LINK_CLASSES) only when
// called. app.js calls wireKey once, in boot.

// The status colors: the stock key's class for each (its entry id), its name, and where the color shows.
const KEY_ACTIVITY = [
  ["local", "Local", "A repeater's own receiver: the RX lamp while someone keys its input, and TX Repeating while it repeats them. The RF in tag, under Links, is this color too."],
  ["network", "Network", "TX Network on a repeater's tile: it's sending audio that came from the hub. The app tag, under Links, is this color too."],
  ["telemetry", "Telemetry", "TX ID on a repeater's tile, and the TX line of a node's full card, while it sends its ID or telemetry. Last heard doesn't list these."],
  ["playback", "Playback", "TX Playback on a repeater's tile, and the TX line of a node's full card, while it plays audio from a linked node. Last heard doesn't list these."],
  ["heat", "Favorite activity", "Rows for nodes on the Favorites list, in Last heard and the hub table. Someone who isn't logged in may not see these."],
  ["linked", "Connected", "In Find a node and Favorites, a node in this color is linked to one of the nodes on this page right now. Those lists are for operators who are logged in. A repeater's health dot uses it too, when its machine is fine."],
  ["keyed", "Transmitting", "A row while that node is talking, in Last heard and the hub table, and a hub's line while someone is on the air."],
];

function wireKey() {
  if (!state.boot?.network) return;
  const footer = document.querySelector("footer.legend");
  const dialog = keyDialog();
  footer.classList.add("key-grouped");
  const title = document.createElement("div");
  title.className = "key-head";
  const name = document.createElement("span");
  name.className = "legend-title";
  name.textContent = "Key";
  const help = keyButton("key-help", "?", "");
  help.title = "What the colors mean";
  help.setAttribute("aria-label", "What the colors mean");
  title.append(name, help);
  const activity = KEY_ACTIVITY.map(([id, label]) => keyButton(`key-item key ${id}`, label, id));
  const links = keyLinks().map(([id, sample]) => {
    const button = keyButton("key-item key-tag-item", "", id);
    button.append(sample);
    return button;
  });
  footer.replaceChildren(title, keyGroup("Activity", activity), keyGroup("Links", links));
  footer.addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (button) openKey(dialog, button.dataset.entry || "");
  });
}

function keyButton(className, text, entry) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = className;
  button.textContent = text;
  if (entry) {
    button.dataset.entry = entry;
    button.title = "What this color means";
  }
  return button;
}

function keyGroup(label, items) {
  const group = document.createElement("div");
  group.className = "key-group";
  group.setAttribute("role", "group");
  const name = document.createElement("span");
  name.className = "key-group-name";
  name.id = `key-group-${label.toLowerCase()}`;
  name.textContent = label;
  group.setAttribute("aria-labelledby", name.id);
  const list = document.createElement("div");
  list.className = "key-items key-tags";
  list.append(...items);
  group.append(name, list);
  return group;
}

// The Links group: RF in and app, then the link classes. A tag standing in for Club or Partner notes the color the site gave it.
// Each is [entry id, its tag as the page draws it, what it means, and its name when the sample isn't just that].
function keyLinks() {
  const rf = tag("RF in", "rf-tag");
  const app = tag("app", "app-tag");
  const items = [
    ["rf-in", rf, "Came in on that repeater's own receiver, in Last heard and a hub's on-the-air line. Local's color."],
    ["app", app, "Someone on a phone or computer app (IAXRPT, DVSwitch, a web transceiver), with no node number of their own. In Last heard, the hub table and a hub's on-the-air line. Network's color."],
  ];
  for (const [name, [label, meaning]] of Object.entries(LINK_CLASSES)) {
    const where = `${meaning}. A link's class, in the hub table and Last heard.`;
    // Fork feature (one tag for who it is, arakasi1/sm-elite#112): rows show a site or partner tag in place of
    // Club or Partner, so the key says which tag stands for which here: "HDC = Club".
    const standIns = keyStandIns(name);
    if (!standIns.length) {
      items.push([`class-${name}`, classTag(name), where]);
      continue;
    }
    const sample = document.createElement("span");
    standIns.forEach((text, index) => {
      const badge = tag(text, "op-tag");
      tintSiteTag(badge);
      sample.append(...(index ? [", "] : []), badge);
    });
    sample.append(" = ", classTag(name));
    const these = standIns.join(", ");
    // Fork fix (a coloured tag shows once, arakasi1/sm-elite#122): the colour a site gave a stand-in tag is noted here,
    // not in an entry of its own.
    const colored = standIns.filter((text) => state.boot.site_tag_colors?.[text]);
    const tags = colored.join(", ");
    let colorNote = "";
    if (colored.length && name === "club") {
      colorNote = ` On its hubs and repeaters, ${tags} is drawn in the color this site gave it.`;
    } else if (colored.length > 1) {
      colorNote = ` ${tags} are drawn on the hubs and repeaters each runs, in the color this site gave them.`;
    } else if (colored.length) {
      colorNote = ` ${tags} is drawn on the hubs and repeaters ${tags} runs, in the color this site gave it.`;
    }
    items.push([`class-${name}`, sample, `${where} Here ${these} ${standIns.length > 1 ? "stand" : "stands"} for ${label}: a row with that tag leaves ${label} out.${colorNote}`, label]);
  }
  return items;
}

// The tags rows show in place of a class: the site's own tag for Club, each partner's tag for Partner.
// Only labelled nodes show a tag (siteTag in js/network.js), so only theirs count.
function keyStandIns(name) {
  const field = { club: "site_tag", partner: "operator" }[name];
  if (!field) return [];
  return [...new Set((state.boot.nodes || []).filter((node) => node.label && node[field]).map((node) => node[field]))];
}

function keyDialog() {
  const dialog = document.createElement("dialog");
  dialog.id = "key-dialog";
  dialog.className = "wide key-dialog";
  dialog.setAttribute("aria-labelledby", "key-dialog-title");
  document.body.append(dialog);
  popup(dialog, { unsaved: () => false });
  return dialog;
}

// Built again on each opening, so the samples carry the site's current labels.
function openKey(dialog, entry) {
  const heading = document.createElement("h2");
  heading.id = "key-dialog-title";
  heading.textContent = "What the colors mean";
  const intro = document.createElement("p");
  intro.className = "hint";
  intro.textContent = "Each color means the same thing wherever it shows on this page.";
  const activity = KEY_ACTIVITY.map(([id, label, where]) => keyEntry(id, keyActivitySample(id), label, where));
  const links = keyLinks().map(([id, sample, where, label]) => keyEntry(id, sample, label || sample.textContent, where));
  dialog.replaceChildren(dialog.querySelector(".popup-x"), heading, intro, keySection("Activity", activity), keySection("Links", links));
  dialog.showModal();
  const target = entry && dialog.querySelector(`[data-entry="${CSS.escape(entry)}"]`);
  if (!target) return;
  // Focusable only now: an entry that could take focus would take it from the ✕ when the ? opens the explainer.
  target.tabIndex = -1;
  target.classList.add("current");
  target.focus();
  target.scrollIntoView({ block: "nearest" });
}

function keySection(label, entries) {
  const section = document.createElement("section");
  section.className = "key-section";
  const heading = document.createElement("h3");
  heading.textContent = label;
  section.append(heading, ...entries);
  return section;
}

// One color: its sample, its name, and where it shows. An item in the key moves focus to its entry.
function keyEntry(id, sample, label, where) {
  const entry = document.createElement("div");
  entry.className = "key-entry";
  entry.dataset.entry = id;
  const box = document.createElement("div");
  box.className = "key-sample key-tags";
  box.setAttribute("aria-hidden", "true");
  box.append(sample);
  const text = document.createElement("div");
  text.className = "key-text";
  const name = document.createElement("strong");
  name.textContent = label;
  const line = document.createElement("p");
  line.textContent = where;
  text.append(name, line);
  entry.append(box, text);
  return entry;
}

// A status color as the page shows it: a tile's lamps, a Last heard row, a hub's on-the-air line, a linked node.
function keyActivitySample(id) {
  const repeater = keyRepeaterName();
  if (id === "local") return keyLamps(keyLamp("lamp-rx on", "RX"), keyLamp("lamp-tx tx-local on", "TX", "Repeating"));
  if (id === "network") return keyLamps(keyLamp("lamp-tx tx-network on", "TX", "Network"));
  if (id === "telemetry") return keyLamps(keyLamp("lamp-tx tx-telemetry on", "TX", "ID"));
  if (id === "playback") return keyLamps(keyLamp("lamp-tx tx-playback on", "TX", "Playback"));
  if (id === "heat") {
    const name = document.createElement("span");
    name.className = "node";
    name.textContent = "A favorite";
    return keyRow("favorite", "7:42 PM", [name], "1:15");
  }
  if (id === "linked") {
    const table = document.createElement("table");
    table.className = "key-mini";
    table.innerHTML = "<tbody><tr><td class='node linked'></td><td></td></tr></tbody>";
    table.querySelector("td.node").textContent = "A linked node";
    table.querySelector("td:last-child").textContent = "In Favorites";
    return table;
  }
  // Fork feature (tags first, arakasi1/sm-elite#109): the first repeater's row as Last heard draws it.
  const first = (state.boot.nodes || []).find((node) => node.role === "repeater");
  let who = first && rfOriginParts(first.id);
  if (!who) {
    const strong = document.createElement("strong");
    strong.textContent = repeater;
    who = [strong, " ", tag("RF in", "rf-tag")];
  }
  const row = keyRow("keyed", "Now", who, "0:07");
  const air = document.createElement("p");
  air.className = "on-air live";
  air.append("On the air: ", repeater, " ", tag("RF in", "rf-tag"));
  const both = document.createElement("div");
  both.className = "key-stack";
  both.append(row, air);
  return both;
}

// The first repeater's label, so the samples read like this site's own page.
function keyRepeaterName() {
  const repeater = (state.boot.nodes || []).find((node) => node.role === "repeater");
  return (repeater && nodeLabel(repeater.id)) || "A repeater";
}

function keyLamps(...lamps) {
  const line = document.createElement("p");
  line.className = "lamps";
  line.append(...lamps);
  return line;
}

function keyLamp(className, text, reason = "") {
  const lamp = document.createElement("span");
  lamp.className = `lamp ${className}`;
  lamp.append(text);
  if (reason) {
    const why = document.createElement("span");
    why.className = "reason";
    why.textContent = reason;
    lamp.append(" ", why);
  }
  return lamp;
}

// A Last heard row: when, who, how long.
function keyRow(className, when, who, length) {
  const table = document.createElement("table");
  table.className = "heard key-mini";
  const row = document.createElement("tr");
  row.className = className;
  for (const content of [[when], who, [length]]) {
    const cell = document.createElement("td");
    cell.append(...content);
    row.append(cell);
  }
  const body = document.createElement("tbody");
  body.append(row);
  table.append(body);
  return table;
}
