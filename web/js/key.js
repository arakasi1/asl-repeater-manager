// Fork feature (grouped key, arakasi1/sm-elite#102, #200). On a site with node
// roles the footer key is just "Key" and a ? that opens an explainer, grouped
// into Activity (the status colors) and Links (the RF in and app tags, the link
// classes, and any site tag with a color): a sample of every color, built from
// the page's own classes so it follows the theme, with a line on where it shows.
// popups.js closes it and sends focus back to the ?. Stock sites keep the plain
// key in index.html.
//
// Where the map is the main view (arakasi1/sm-elite#217) there are no tiles and no
// on-the-air line, so the explainer names the repeaters' cards and the map instead.
//
// Loaded after network.js and before app.js; uses their globals (state, $,
// networkNode, nodeLabel, tag, classTag, tintSiteTag, rfOriginParts, LINK_CLASSES) and
// hub-tabs.js's hubTabsOn only when called. app.js calls wireKey once, in boot.

// The status colors: the stock key's class for each (its sample's id), its name, and where the color shows.
// keyActivity() swaps in KEY_ACTIVITY_MAP's lines where the map is the main view.
const KEY_ACTIVITY = [
  ["local", "Local", "A repeater's own receiver: the RX lamp while someone keys its input, and TX Repeating while it repeats them. The RF in tag, under Links, is this color too."],
  ["network", "Network", "TX Network on a repeater's tile: it's sending audio that came from the hub. The app tag, under Links, is this color too."],
  ["telemetry", "Telemetry", "TX ID on a repeater's tile, and the TX line of a node's full card, while it sends its ID or telemetry. Last heard doesn't list these."],
  ["playback", "Playback", "TX Playback on a repeater's tile, and the TX line of a node's full card, while it plays audio from a linked node. Last heard doesn't list these."],
  ["heat", "Favorite activity", "Rows for nodes on the Favorites list, in Last heard and the hub table. Someone who isn't logged in may not see these."],
  ["linked", "Connected", "In Find a node and Favorites, a node in this color is linked to one of the nodes on this page right now. Those lists are for operators who are logged in. A repeater's health dot uses it too, when its machine is fine."],
  ["keyed", "Transmitting", "A row while that node is talking, in Last heard and the hub table, and a hub's line while someone is on the air."],
];
const KEY_ACTIVITY_MAP = {
  network: "TX Network on a repeater's card: it's sending audio that came from the hub. The app tag, under Links, is this color too.",
  telemetry: "TX ID on a repeater's card, and the TX line of a node's full card, while it sends its ID or telemetry. Last heard doesn't list these.",
  playback: "TX Playback on a repeater's card, and the TX line of a node's full card, while it plays audio from a linked node. Last heard doesn't list these.",
  keyed: "A row while that node is talking, in Last heard and the hub table. On the map it fills whoever is talking, and the top of a repeater's card while someone talks on its own receiver.",
};

function keyActivity() {
  if (!hubTabsOn()) return KEY_ACTIVITY; // js/hub-tabs.js
  return KEY_ACTIVITY.map(([id, label, where]) => [id, label, KEY_ACTIVITY_MAP[id] || where]);
}

function wireKey() {
  if (!state.boot?.network) return;
  const dialog = keyDialog();
  const head = document.createElement("div");
  head.className = "key-head";
  const name = document.createElement("span");
  name.className = "legend-title";
  name.textContent = "Key";
  const help = document.createElement("button");
  help.type = "button";
  help.className = "key-help";
  help.textContent = "?";
  help.title = "What the colors mean";
  help.setAttribute("aria-label", "What the colors mean");
  help.addEventListener("click", () => openKey(dialog));
  head.append(name, help);
  document.querySelector("footer.legend").replaceChildren(head);
}

// The Links group: RF in and app, then the link classes. A tag standing in for Club or Partner notes the color the site gave it.
// Each is [its tag as the page draws it, what it means, and its name when the sample isn't just that].
function keyLinks() {
  const rf = tag("RF in", "rf-tag");
  const app = tag("app", "app-tag");
  const map = hubTabsOn(); // js/hub-tabs.js: the map's panels have no on-the-air line
  const items = [
    [rf, `Came in on that repeater's own receiver, in Last heard${map ? "" : " and a hub's on-the-air line"}. Local's color.`],
    [app, `Someone on a phone or computer app (IAXRPT, DVSwitch, a web transceiver), with no node number of their own. In Last heard${map ? " and the hub table" : ", the hub table and a hub's on-the-air line"}. Network's color.`],
  ];
  for (const [name, [label]] of Object.entries(LINK_CLASSES)) {
    const where = `${linkClassMeaning(name)}. A link's class, in the hub table and Last heard.`; // bridges: js/network.js
    // Fork feature (one tag for who it is, arakasi1/sm-elite#112): rows show a site or partner tag in place of
    // Club or Partner, so the key says which tag stands for which here: "HDC = Club".
    const standIns = keyStandIns(name);
    if (!standIns.length) {
      items.push([classTag(name), where]);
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
    // Fork fix (a colored tag shows once, arakasi1/sm-elite#122): the color a site gave a stand-in tag is noted here,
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
    items.push([sample, `${where} Here ${these} ${standIns.length > 1 ? "stand" : "stands"} for ${label}: a row with that tag leaves ${label} out.${colorNote}`, label]);
  }
  return items;
}

// The tags rows show in place of a class: the site's own tag for Club, each partner's tag for Partner.
// Only labeled nodes show a tag (siteTag in js/network.js), so only theirs count.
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
function openKey(dialog) {
  const heading = document.createElement("h2");
  heading.id = "key-dialog-title";
  heading.textContent = "What the colors mean";
  const intro = document.createElement("p");
  intro.className = "hint";
  intro.textContent = "Each color means the same thing wherever it shows on this page.";
  const activity = keyActivity().map(([id, label, where]) => keyEntry(keyActivitySample(id), label, where));
  const links = keyLinks().map(([sample, where, label]) => keyEntry(sample, label || sample.textContent, where));
  dialog.replaceChildren(dialog.querySelector(".popup-x"), heading, intro, keySection("Activity", activity), keySection("Links", links));
  dialog.showModal();
}

function keySection(label, entries) {
  const section = document.createElement("section");
  section.className = "key-section";
  const heading = document.createElement("h3");
  heading.textContent = label;
  section.append(heading, ...entries);
  return section;
}

// One color: its sample, its name, and where it shows.
function keyEntry(sample, label, where) {
  const entry = document.createElement("div");
  entry.className = "key-entry";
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

// A status color as the page shows it: a tile's or card's lamps, a Last heard row, a hub's on-the-air line, a linked node.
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
  const row = keyRow("keyed talking", "Now", who, "0:07");
  if (hubTabsOn()) return row; // js/hub-tabs.js: no on-the-air line where the map is the main view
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
