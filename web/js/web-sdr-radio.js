// A Web SDR's radios (#398): what each is called, and which one this viewer is on. Moving to another moves nobody else, and
// each browser remembers a move. Nothing here touches the page, so plain node tests it (tests/test_web_sdr_page.py).

const WEB_SDR_RADIOS = 50; // at most, of those a Web SDR lists
const WEB_SDR_MOVING = 5000; // ms to wait for a radio that was asked for, which may never come
const WEB_SDR_NUMBERED = 1000; // ids that keep their numbers, for a Web SDR that names its radios anew all the time

// The radios in a Web SDR's list of bands, in its order: { id, name }. A radio has no name of its own in there, so it gets
// what the names of its bands start with, or the whole name of the only one, or "" where they have nothing in common.
function webSdrRadios(profiles) {
  const found = new Map();
  for (const profile of profiles) {
    const [, id] = /^([^|]{1,200})\|/.exec(typeof profile?.id === "string" ? profile.id : "") ?? [];
    if (!id || (!found.has(id) && found.size >= WEB_SDR_RADIOS)) continue;
    if (!found.has(id)) found.set(id, []);
    found.get(id).push(webSdrText(profile.name).split(/\s+/).filter(Boolean));
  }
  return [...found].map(([id, [first, ...others]]) => {
    const differs = first.findIndex((word, index) => others.some((words) => words[index] !== word));
    const words = others.length && differs >= 0 ? first.slice(0, differs) : first;
    return { id, name: words.join(" ").replace(/[\s:,;|/(–—-]+$/, "") };
  });
}

// Keeps to the radio this browser chose (`chosen`, an id, or "" for the one the Web SDR starts with), over all of a page's
// connections; `ask(id)` asks the Web SDR for one.
//   list      the radios, each with a name: "Radio 2" for one that has none, the same number as long as the page is open
//   picked    the id of the one the viewer is on or has just asked for
//   asked     whether one was asked for and hasn't come. Whoever has the clock calls late() after WEB_SDR_MOVING of that
//   moving    whether the viewer is about to be on another: one was asked for, or the browser's choice may still be
//   lost      the name of the radio that stopped working, after the Web SDR moved the viewer off it; "" once it is back or
//             they picked one
//   missed    the name of the one that was asked for and didn't come, since it failed just then; "" once it has or they picked one
function webSdrRadio(chosen, ask) {
  const numbers = new Map(); // by id, in the order they came
  let on = null; // the one shown last
  let asked = null;
  let fresh = true; // nothing is known of this connection yet
  let lost = null;
  let missed = null;
  const find = (wanted) => radio.list.find((one) => one.id === wanted);
  const radio = {
    list: [],
    get picked() { return (asked ?? on)?.id ?? ""; },
    get asked() { return Boolean(asked); },
    get moving() { return Boolean(asked || (fresh && chosen)); },
    get lost() { return lost?.name ?? ""; },
    get missed() { return missed?.name ?? ""; },
    // There is a new connection, and the Web SDR starts it on a radio of its own choice.
    renew() {
      fresh = true;
      asked = null;
    },
    late() {
      missed = asked;
      asked = null;
    },
    // The connection (webSdrConnect) has another list, or another band.
    seen({ radios, radio: id }) {
      radio.list = radios.map((one) => {
        if (numbers.size >= WEB_SDR_NUMBERED) numbers.clear();
        if (!numbers.has(one.id)) numbers.set(one.id, numbers.size + 1);
        return { id: one.id, name: one.name || `Radio ${numbers.get(one.id)}` };
      });
      if (lost && find(lost.id)) lost = null;
      if (asked && !find(asked.id) && !(fresh && !radios.length)) radio.late(); // it failed
      if (!id || !radios.length) return; // on a new connection the band comes before the list
      if (fresh) {
        fresh = false;
        if (chosen && chosen !== id && find(chosen)) {
          asked = find(chosen);
          ask(chosen);
          return;
        }
      }
      if (id === asked?.id) asked = null;
      if (id === missed?.id) missed = null;
      // The list has only radios that work, so off one that is still in it is somebody's choice.
      if (on && on.id !== id && !find(on.id)) lost = on;
      // One that fails is off the list a moment before the viewer is moved, and its name is still needed.
      if (find(id)) on = find(id);
    },
    pick(id) {
      const before = radio.picked;
      chosen = id;
      lost = missed = null;
      if (id === before) return;
      asked = find(id) ?? { id, name: "" };
      ask(id);
    },
  };
  return radio;
}
