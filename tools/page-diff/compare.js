// Compares two pages as read.js reads them: what tools/page-diff.sh prints.

// The differences, a line each, in the order of the page.
function differences(base, work) {
  const lines = [];
  if (base.overflow !== work.overflow) lines.push(`the page runs over sideways by: ${base.overflow} px -> ${work.overflow} px`);
  const styled = (page, place) => Object.fromEntries(page.properties.map((property, index) => [property, page.styles[place][index]]));

  // Says how a style changed, and returns all of it. What only follows from another change isn't said: `above` is how the
  // parent's style changed, which most of what is in it inherits, and borders, outlines and more take an element's own
  // color unless they are given one, so with those a new color would be a dozen lines.
  const sayStyle = (say, was, is, above) => {
    const changed = changes(was, is);
    for (const [property, change] of Object.entries(changed)) {
      if (above[property] !== change && (property === "color" || changed.color !== change)) say(`${property} ${change}`);
    }
    return changed;
  };
  // An origin is given in pixels, so with another size it is another one by itself.
  const saySize = (say, was, is) => {
    for (const [name, change] of Object.entries(changes(was, is))) {
      if (["width", "height"].includes(name) || (name in was && name in is && !isResized(was, is))) say(`${name} ${change}`);
    }
  };

  // Returns whether anything in the element differs. `above` is how the parent's style changed.
  const compare = (a, b, path, above) => {
    const at = lines.length;
    const say = (what) => lines.push(`${path}: ${what}`);
    if (a.name !== b.name) say(`tag ${a.name} -> ${b.name}`);
    const attributes = changes(quoted(a.attributes), quoted(b.attributes));
    for (const [name, change] of Object.entries(attributes)) say(`${name} ${change}`);
    for (const [name, change] of Object.entries(changes(quoted(a.live), quoted(b.live)))) {
      if (!(name in attributes)) say(`live ${name} ${change}`); // else it most likely follows from its attribute
    }
    if (a.text !== b.text) say(`text ${JSON.stringify(a.text)} -> ${JSON.stringify(b.text)}`);

    const [was, is] = [styled(base, a.style), styled(work, b.style)];
    if (was.display !== is.display && [was.display, is.display].includes("none")) {
      say(`display ${was.display} -> ${is.display}`);
      return true; // everything in it has another size now
    }
    const changed = sayStyle(say, was, is, above);
    const resized = isResized(a.size, b.size);
    for (const pseudo of new Set([...Object.keys(a.pseudos), ...Object.keys(b.pseudos)])) {
      const [from, to] = [a.pseudos[pseudo], b.pseudos[pseudo]];
      const sayOf = (what) => say(`${pseudo} ${what}`);
      if (!from || !to) sayOf(to ? "added" : "gone");
      else {
        sayStyle(sayOf, styled(base, from.style), styled(work, to.style), changed);
        if (!resized) saySize(sayOf, from.size, to.size); // else it may only follow from the element's
      }
    }

    let inside = false;
    for (const [from, to, child] of childrenOf(a, b, path)) {
      if (from && to) inside = compare(from, to, child, changed) || inside;
      else {
        lines.push(`${child}: only in ${to ? "the working tree" : "the base"}`);
        inside = true;
      }
    }
    // What is around a difference is often another size for it alone, and that would hide the cause in a list of them.
    if (!inside || !resized) saySize(say, a.size, b.size);
    return lines.length > at;
  };
  compare(base.tree, work.tree, "html", {});

  // Any other change moves what comes after it. So a place counts only where nothing else differs: then what moved it is
  // something not read, such as a space between two buttons.
  const comparePlaces = (a, b, path) => {
    if (String(a.place) !== String(b.place)) lines.push(`${path}: moved from ${a.place.join(", ")} px to ${b.place.join(", ")} px in its parent`);
    for (const [from, to, child] of childrenOf(a, b, path)) comparePlaces(from, to, child);
  };
  if (!lines.length) comparePlaces(base.tree, work.tree, "html");
  return lines;
}

// { name: "from -> to" } for what differs between two styles, or two lists of attributes.
function changes(was, is) {
  const value = (of, name) => of[name] ?? "not there";
  return Object.fromEntries([...new Set([...Object.keys(was), ...Object.keys(is)])]
    .filter((name) => was[name] !== is[name]).map((name) => [name, `${value(was, name)} -> ${value(is, name)}`]));
}

function quoted(values) {
  return Object.fromEntries(Object.entries(values).map(([name, value]) => [name, JSON.stringify(value)]));
}

function isResized(was, is) {
  return was.width !== is.width || was.height !== is.height;
}

// The children of an element on both pages in pairs, as paired() has them, each with its path: [from, to, path].
function childrenOf(a, b, path) {
  const names = new Map();
  return paired(a.children, b.children).map(([from, to]) => {
    const name = named(to ?? from);
    names.set(name, (names.get(name) ?? 0) + 1);
    const count = names.get(name) > 1 ? `(${names.get(name)})` : "";
    // An id is on the page once, as <body> is, so a path needs nothing before it.
    return [from, to, (to ?? from).attributes.id || name === "body" ? name : `${path} > ${name}${count}`];
  });
}

// An element in a path: its tag, id and classes, but <body>'s many would only make every path longer.
function named({ name, attributes }) {
  if (name === "body") return name;
  const classes = (attributes.class ?? "").split(/\s+/).filter(Boolean);
  return [name, attributes.id ? `#${attributes.id}` : "", ...classes.map((item) => `.${item}`)].join("");
}

// The children of an element on both pages in pairs, [from, to], and a missing one where the other page has none: first the
// longest run of those with the same name, then between them those with the same tag, whose classes changed.
function paired(before, after) {
  const [a, b] = [before.map(named), after.map(named)];
  const longest = Array.from({ length: a.length + 1 }, () => new Array(b.length + 1).fill(0));
  for (let i = a.length - 1; i >= 0; i -= 1) {
    for (let j = b.length - 1; j >= 0; j -= 1) {
      longest[i][j] = a[i] === b[j] ? longest[i + 1][j + 1] + 1 : Math.max(longest[i + 1][j], longest[i][j + 1]);
    }
  }
  const pairs = [];
  let [gone, added] = [[], []];
  const close = () => {
    for (const from of gone) {
      const like = added.findIndex((to) => to.name === from.name && to.attributes.id === from.attributes.id);
      if (like >= 0) pairs.push(...added.splice(0, like + 1).map((to, index) => [index === like ? from : undefined, to]));
      else pairs.push([from, undefined]);
    }
    pairs.push(...added.map((to) => [undefined, to]));
    [gone, added] = [[], []];
  };
  for (let i = 0, j = 0; i < a.length || j < b.length;) {
    if (i < a.length && j < b.length && a[i] === b[j]) {
      close();
      pairs.push([before[i], after[j]]);
      i += 1;
      j += 1;
    } else if (j === b.length || (i < a.length && longest[i + 1][j] >= longest[i][j + 1])) {
      gone.push(before[i]);
      i += 1;
    } else {
      added.push(after[j]);
      j += 1;
    }
  }
  close();
  return pairs;
}
