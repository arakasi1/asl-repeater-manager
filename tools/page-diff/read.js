// What of the page tools/page-diff.sh compares. Runs in the page, so it can use nothing from the other files.

// Every element from <html> down, as { name, attributes, live, text, place, size, style, pseudos, children }:
//   live:    what a script or the visitor sets that no attribute shows, such as an input's value
//   place:   where it is from its parent's corner, [x, y]
//   size:    its width and height, and the origins of its transform and perspective if it has those, which go by its size
//   style:   a place in `styles`, since most elements share theirs: a list of values in the order of `properties`
//   pseudos: { "::before": { size, style } } and so on, those it has
function readPage() {
  const LEFT_OUT = new Set(["SCRIPT", "STYLE", "LINK", "META"]);
  // An element's `size` has the first four, and block and inline ones repeat others.
  const REPEATED = /^(width|height|perspective-origin|transform-origin)$|(^|-)(block|inline)(-|$)/;
  for (const animation of document.getAnimations()) {
    // Where an animation is depends on when we look: read what the element comes to rest at.
    if (animation instanceof CSSTransition) animation.finish();
    else animation.cancel();
  }
  const properties = [...getComputedStyle(document.documentElement)].filter((property) => !REPEATED.test(property));
  const styles = [];
  const places = new Map();
  const styleOf = (computed) => {
    const values = properties.map((property) => computed.getPropertyValue(property));
    const key = values.join("\n");
    if (!places.has(key)) places.set(key, styles.push(values) - 1);
    return places.get(key);
  };
  // Animations were just ended, so what one turns or scales isn't transformed now.
  const originsOf = ({ transform, rotate, scale, offsetPath, animationName, transformOrigin, perspective, perspectiveOrigin }) => ({
    ...([transform, rotate, scale, offsetPath, animationName].some((value) => value !== "none") && { "transform-origin": transformOrigin }),
    ...(perspective !== "none" && { "perspective-origin": perspectiveOrigin }),
  });
  const pseudosOf = (element, { display }) => {
    const there = ["::before", "::after"].filter((pseudo) => !["none", "normal"].includes(getComputedStyle(element, pseudo).content));
    if (display.includes("list-item")) there.push("::marker");
    if (element.placeholder) there.push("::placeholder");
    if (element.type === "file") there.push("::file-selector-button");
    if (element.matches("dialog, [popover]")) there.push("::backdrop");
    return Object.fromEntries(there.map((pseudo) => {
      const computed = getComputedStyle(element, pseudo);
      return [pseudo, { size: { width: computed.width, height: computed.height, ...originsOf(computed) }, style: styleOf(computed) }];
    }));
  };
  const LIVE = ["value", "checked", "indeterminate", "selected", "scrollTop", "scrollLeft"];
  const liveOf = (element) => ({
    // Not <html>'s scrolling: run.js scrolls to the map, and how far depends on what is above it.
    ...Object.fromEntries(LIVE.filter((name) => name in element && element !== document.documentElement).map((name) => [name, element[name]])),
    ...(element === document.activeElement && { focus: true }),
  });
  const tenth = (value) => Math.round(value * 10) / 10;
  const textOf = (element, { whiteSpaceCollapse }) => {
    const text = [...element.childNodes].filter((node) => node.nodeType === Node.TEXT_NODE).map((node) => node.data).join(" ");
    return whiteSpaceCollapse === "collapse" ? text.replace(/\s+/g, " ").trim() : text;
  };
  const read = (element, from = { x: 0, y: 0 }) => {
    const box = element.getBoundingClientRect();
    const computed = getComputedStyle(element);
    return {
      name: element.localName,
      attributes: Object.fromEntries([...element.attributes].map(({ name, value }) => [name, value])),
      live: liveOf(element),
      text: textOf(element, computed),
      place: [tenth(box.x - from.x), tenth(box.y - from.y)],
      size: { width: `${tenth(box.width)} px`, height: `${tenth(box.height)} px`, ...originsOf(computed) },
      style: styleOf(computed),
      pseudos: pseudosOf(element, computed),
      children: [...element.children].filter((child) => !LEFT_OUT.has(child.tagName)).map((child) => read(child, box)),
    };
  };
  const { scrollWidth, clientWidth } = document.documentElement;
  return { tree: read(document.documentElement), properties, styles, overflow: scrollWidth - clientWidth };
}
