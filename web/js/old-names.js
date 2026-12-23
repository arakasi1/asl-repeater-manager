"use strict";
// Before 1.0.0 the project had another name, and this browser's choices were saved under it. Move them to today's keys,
// so nobody has to pick a theme or their alerts again. The old keys go, or a choice cleared later would come back.
try {
  for (const old of Object.keys(localStorage).filter((key) => key.startsWith("smelite-"))) {
    const key = `asl-rm-${old.slice("smelite-".length)}`;
    if (localStorage.getItem(key) === null) localStorage.setItem(key, localStorage.getItem(old));
    localStorage.removeItem(old);
  }
} catch {
  // Storage is off or full: the page works with its defaults.
}
