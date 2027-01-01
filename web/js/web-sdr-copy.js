// The Web SDR's own bookmarks, for an admin to copy from (#404): reading them, sorting them against the site's list, and what
// is ticked. It connects by webSdrChecks, so what goes wrong has Check's words, and the two are never too close together.
//
// Nothing here touches the page, so plain node tests it (tests/test_web_sdr_copy.py). Loaded after js/web-sdr-bookmarks.js
// and js/web-sdr-check.js.

const WEB_SDR_NO_LIST = "The Web SDR works, but it didn't send its bookmarks. Try again in a few minutes.";
const WEB_SDR_RADIO_GONE = "That radio isn't there any more. Pick another.";

// Reads its own bookmarks for the band shown on a radio (`chosen`, an id, or "" while nobody has picked one) and hangs up as
// soon as they are there. done(found) is told once what it came to:
//   { band, link }       the list is link.bookmarks, and can be empty; link.offers has the modes
//   { radios }           there are several, { id, name } each, and somebody has to pick; with `words` where the one picked is gone
//   { words, outcome }   it didn't work; `outcome` is Check's, "works" where only the list is missing
// Returns what ends it unheard.
function webSdrCopyRead(checks, chosen, done) {
  let link = null;
  const radio = webSdrRadio(chosen, (id) => link.send("setsdr", { params: { sdr: id } }));
  const several = () => radio.list.length > 1;
  return checks.run(({ outcome, link: last, band }) => {
    link = last;
    if (outcome !== "works") done({ outcome, words: webSdrFinds(outcome, link) });
    else if (several() && !chosen) done({ radios: radio.list });
    else if (several() && link.radio !== chosen) done({ radios: radio.list, words: WEB_SDR_RADIO_GONE });
    else if (!link.bookmarks || !link.offers) done({ outcome, words: WEB_SDR_NO_LIST });
    else done({ band, link });
  }, (now) => {
    link = now;
    radio.seen(link);
    if (!radio.list.length || radio.moving) return false;
    return several() && link.radio !== chosen ? true : Boolean(link.bookmarks && link.offers);
  });
}

const WEB_SDR_NAME = 40; // characters of a bookmark's name: the server's MOST_CHARACTERS
const WEB_SDR_OTHER_MODE = /^[a-z0-9-]{1,32}$/; // what the server takes for one of the Web SDR's own: its OTHER_MODE
const WEB_SDR_RIDES = 20; // modes that a text mode can ride on, at most
const WEB_SDR_SILENT = "empty"; // what OpenWebRX has a mode without any sound ride on

// A name as the server will keep it (clean_name in asl_rm/scheduled_links.py), or a copied one would differ from the Web SDR's
// for good: on one line, without what doesn't show, and no longer than it may be.
function webSdrCopyName(text) {
  const whole = Array.from(webSdrText(text, 1000).replace(/\p{C}/gu, " ").split(/\s+/).filter(Boolean).join(" "));
  return { name: whole.slice(0, WEB_SDR_NAME).join("").trimEnd(), cut: whole.length > WEB_SDR_NAME };
}

// What one of its own bookmarks is heard in, by what the Web SDR says of its modes (`offers`): `mode`, a key, and for a text
// mode, which becomes the one it rides on, its name as `text`. { silent }, its name, where there is nothing that could be heard
// here, and null where it doesn't say enough.
function webSdrCopyMode(offers, { modulation: key, underlying }) {
  if (typeof key !== "string") return null;
  const find = (wanted) => offers.find((offer) => offer?.modulation === wanted);
  const ours = (wanted) => WEB_SDR_MODES.some((mode) => mode.key === wanted);
  const heard = (wanted, offer) => ours(wanted) || (offer && offer.type !== "digimode" && !offer.underlying && WEB_SDR_OTHER_MODE.test(wanted));
  const own = find(key);
  const name = webSdrText(own?.name).trim() || key.slice(0, WEB_SDR_MOST.text).toUpperCase();
  if (WEB_SDR_WIDE.has(key)) return { silent: name };
  if (heard(key, own)) return { mode: key, text: "" };
  if (!Array.isArray(own?.underlying)) return null;
  const rides = own.underlying.slice(0, WEB_SDR_RIDES);
  // Some can ride on more than one, and then the bookmark says which.
  const on = rides.includes(underlying) ? underlying : rides[0];
  if (on === WEB_SDR_SILENT || WEB_SDR_WIDE.has(on)) return { silent: name };
  return typeof on === "string" && heard(on, find(on)) ? { mode: on, text: name } : null;
}

// Its own bookmarks as the admin gets to see them, against the site's list (`listed`) and the repeaters (webSdrPlaced). Each
// is in one of these:
//   fresh, differ   to tick, lowest first: { name, frequency, mode, text, cut, was, rivals }. `was` is what is in the list on that
//                   frequency, { name, mode }, or null, `cut` that the name was too long, and `rivals` how many there are to
//                   tick on that frequency, this one included
//   same, repeaters, twice, unusable   how many: in the list already, on a repeater's channel, there more than once, and not a
//                   bookmark of this band that can be kept
//   silent          the names of the modes of those that can't be heard here
// `more` is true where there were more than WEB_SDR_OWN, and only so many were looked at.
function webSdrCopySort({ bookmarks, offers }, band, listed, placed) {
  const found = { fresh: [], differ: [], same: 0, repeaters: 0, twice: 0, unusable: 0, silent: [], more: bookmarks.length > WEB_SDR_OWN };
  const there = new Map(listed.map((one) => [one.frequency, one]));
  const seen = new Set();
  const rivals = new Map(); // by frequency
  for (const own of bookmarks.slice(0, WEB_SDR_OWN)) {
    const frequency = own?.frequency;
    const { name, cut } = webSdrCopyName(own?.name);
    if (!Number.isInteger(frequency) || frequency < 1 || !webSdrWithin(band, frequency) || !name) {
      found.unusable += 1;
      continue;
    }
    if (webSdrOnRepeater(frequency, placed)) {
      found.repeaters += 1;
      continue;
    }
    const { mode, text, silent } = webSdrCopyMode(offers, own) ?? {};
    const which = JSON.stringify([frequency, name, mode]);
    const before = there.get(frequency);
    if (silent) found.silent.push(silent);
    else if (!mode) found.unusable += 1;
    else if (seen.has(which)) found.twice += 1;
    else if (before?.name === name && before.mode === mode) found.same += 1;
    else {
      found[before ? "differ" : "fresh"].push({ name, frequency, mode, text, cut, was: before ? { name: before.name, mode: before.mode } : null });
      rivals.set(frequency, (rivals.get(frequency) ?? 0) + 1);
    }
    seen.add(which);
  }
  for (const entries of [found.fresh, found.differ]) {
    entries.sort((a, b) => a.frequency - b.frequency);
    for (const entry of entries) entry.rivals = rivals.get(entry.frequency);
  }
  return found;
}

// What was only counted, a sentence for each.
function webSdrCopyCounts({ same, repeaters, twice, unusable, silent, more }) {
  const count = (many, one, others) => (many ? [`${many} ${many === 1 ? one : others}`] : []);
  const modes = [...new Set(silent)];
  const named = modes.length > 3 ? `${modes.slice(0, 3).join(", ")} and more` : modes.join(", ");
  const why = "no name, no frequency in this band, or a mode the Web SDR doesn't describe.";
  return [
    ...count(same, "is in the list already.", "are in the list already."),
    ...count(repeaters, "is on a repeater's frequency, where only the repeater shows.", "are on repeaters' frequencies, where only the repeater shows."),
    ...count(silent.length, `is in a mode that can't be heard here (${named}).`, `are in ${modes.length > 1 ? "modes" : "a mode"} that can't be heard here (${named}).`),
    ...count(twice, "is there twice.", "are there twice."),
    ...count(unusable, `can't be used: it has ${why}`, `can't be used: they have ${why}`),
    ...(more ? [`There are more than ${WEB_SDR_OWN}, and only the first ${WEB_SDR_OWN} were looked at.`] : []),
  ];
}

const WEB_SDR_HOLDS = 200; // bookmarks in the site's list: the server's MOST

// The checklist while somebody goes through it.
//   link, sorted    what was read, and webSdrCopySort of it
//   ticked, sent    the entries that are ticked, and the same for the server
//   right, words    whether they can be copied, and how much room the list has
//   turn(entry)     ticks one, in place of another on its frequency, or unticks it
//   all()           ticks the new ones, as many as fit and one for each frequency, lowest first
//   changed(list)   the site's list is another now: a tick stays only where what was there is the same
function webSdrCopyTicks(link, band, listed, placed) {
  const ticked = new Map(); // by frequency, so that there is one for each
  const added = () => [...ticked.values()].filter(({ was }) => !was).length;
  const ticks = {
    link,
    sorted: webSdrCopySort(link, band, listed, placed),
    get ticked() { return [...ticked.values()]; },
    get sent() { return ticks.ticked.map(({ name, frequency, mode, was }) => ({ name, frequency, mode, was })); },
    get right() { return ticked.size > 0 && added() <= WEB_SDR_HOLDS - listed.length; },
    get words() {
      const [room, fresh] = [WEB_SDR_HOLDS - listed.length, added()];
      if (!room && !fresh) return `The list is full: it has ${listed.length} bookmarks, and no new one fits. One that differs takes no room.`;
      const has = `The list ${listed.length ? `has ${listed.length} bookmark${listed.length === 1 ? "" : "s"}` : "is empty"} and holds ${WEB_SDR_HOLDS}`;
      if (fresh > room) {
        const fit = fresh === 1 ? "the new one that is ticked doesn't fit" : `${room ? `only ${room}` : "none"} of these ${fresh} new ones fit${room > 1 ? "" : "s"}`;
        return `${has}, so ${fit}. Untick ${fresh - room}.`;
      }
      const left = room - fresh;
      return `${has}: ${left ? `${left}${fresh ? " more" : ""} new one${left === 1 ? " fits" : "s fit"}` : "no more new ones fit"}.`;
    },
    turn(entry) {
      if (ticked.get(entry.frequency) === entry) ticked.delete(entry.frequency);
      else ticked.set(entry.frequency, entry);
    },
    all() {
      for (const entry of ticks.sorted.fresh) {
        if (added() >= WEB_SDR_HOLDS - listed.length) return;
        if (!ticked.has(entry.frequency)) ticked.set(entry.frequency, entry);
      }
    },
    changed(list) {
      listed = list;
      ticks.sorted = webSdrCopySort(link, band, listed, placed);
      const same = (a, b) => JSON.stringify(a) === JSON.stringify({ ...b, rivals: a.rivals });
      const before = ticks.ticked;
      ticked.clear();
      for (const one of before) {
        const entry = [...ticks.sorted.fresh, ...ticks.sorted.differ].find((other) => same(one, other));
        if (entry) ticked.set(entry.frequency, entry);
      }
    },
  };
  return ticks;
}
