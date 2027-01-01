// The site's bookmarks on its Web SDR (#402): which of them show, the mode each is heard in, and where they go in the dock's
// row. Nothing here touches the page, so plain node tests it (tests/test_web_sdr_bookmarks.py). Loaded after
// js/web-sdr-band.js and js/web-sdr-modes.js.

// Hz. Closer than this, a bookmark and a repeater are on the same channel. A frequency that someone wrote with three decimals
// is off by less, as 446.006 for 446.00625, and the closest channels there are lie 5 kHz apart.
const WEB_SDR_SAME = 1000;
const WEB_SDR_WIDEST = 1e6; // Hz to each side: no filter is wider
const WEB_SDR_TICK_WIDE = 9; // pixels to point at, of which the middle two show

// The repeaters' place (webSdrPlaced) that is on a bookmark's channel, or null. There only the repeater shows.
function webSdrOnRepeater(frequency, placed) {
  return placed.find((place) => Math.abs(place.frequency - frequency) < WEB_SDR_SAME) ?? null;
}

// A frequency typed in MHz, in whole Hz, or null. By its digits, since 8.2 * 1e6 isn't whole.
function webSdrHertz(text) {
  const [, whole = "", decimals = ""] = /^\s*(\d{0,7})(?:\.(\d{0,6}))?\s*(?:MHz)?\s*$/i.exec(text) ?? [];
  return whole || decimals ? Number(whole) * 1e6 + Number(decimals.padEnd(6, "0")) : null;
}

// The mode a bookmark is heard in, by its key: one of ours, or else one of the Web SDR's own, by what `link` has of them
// as they came (`offers`). Whatever it says of it, or before it has, there is a name and a filter.
function webSdrModeOf(link, key) {
  const ours = WEB_SDR_MODES.find((mode) => mode.key === key);
  if (ours) return ours;
  const own = link?.offers?.find((offer) => offer?.modulation === key);
  const { low_cut: low, high_cut: high } = own?.bandpass ?? {};
  const right = [low, high].every((edge) => Number.isFinite(edge) && Math.abs(edge) <= WEB_SDR_WIDEST) && low < high;
  return { key, name: webSdrText(own?.name).trim() || key.toUpperCase(), ...(right ? { low, high } : { low: -4000, high: 4000 }), squelched: own?.squelch === true };
}

// Where the bookmarks go along `size` pixels, given each one's place (`at`) and how wide its name is: its `left` and `width`,
// in the order given, and whether it is `named` or a tick. A name is whole, over its own frequency and `gap` pixels from
// whatever is beside it; where that can't be, it is a tick. Ticks that would lie on each other move aside, and where there are
// very many they are narrower, so that the mouse finds each.
function webSdrRow(names, size, gap) {
  const places = webSdrSpread(names.map(({ at }) => ({ at, width: Math.min(WEB_SDR_TICK_WIDE, size / names.length) })), size, 0);
  const order = names.map((_name, index) => index).sort((a, b) => places[a].left - places[b].left);
  let from = 0; // where there is room from
  for (const [turn, index] of order.entries()) {
    const tick = places[index];
    const { width } = names[index];
    const next = places[order[turn + 1]];
    const to = next ? next.left - gap : size;
    const named = to - from >= width;
    const left = Math.max(from, Math.min(to - width, tick.left + (tick.width - width) / 2));
    places[index] = { ...(named ? { left, width } : tick), named };
    // A tick needs its distance only from a name, which `to` and `from` keep for the name.
    from = places[index].left + places[index].width + gap;
  }
  return places;
}
