// Fork feature (network map, arakasi1/sm-elite#184): whether the page counts as one with a map open. While any page does,
// the server polls every node of ours and, with network_map = asl, asks AllStarLink for stats, and hub cards open on their
// maps: so a page counts only while its tab is visible and at least one of its maps is on the screen.
//
// After the last one leaves it (scrolled away, every card on List, or the section closed) the page goes on counting for
// NETMAP_LINGER, so that scrolling past a map doesn't close the branches someone has open. It stops at once when the
// tab is hidden, and when no map is left to come back to: the cards gone, or every hub empty.
//
// A map off the screen keeps its last drawing, and its height with it, and catches up when it comes back.
//
// Loaded after shown-report.js and netmap.js; uses netmap.js's netmapState, netmapShown and netmapDraw and hub-tabs.js's
// paintHubAir only when called. Those two and netmap-timer.js call the functions here; app.js calls netmapResume.

const NETMAP_LINGER = 30_000; // milliseconds
// seen: whether a map was on the screen at the last look. linger: the timer that runs after the last one left, or 0.
// fresh: whether the last message is still kept up to date; once the page stops counting, the talkers in it are old.
const netmapWatch = { seen: false, linger: 0, fresh: false };

const netmapReport = shownReport("netmap", "open", netmapOpen);

document.addEventListener("visibilitychange", netmapSync);

// The maps someone can see now.
function netmapOnScreen() {
  return netmapShown().filter((map) => map.inView.size > 0);
}

// Whether the page counts, its tab's visibility aside.
function netmapOpen() {
  return netmapOnScreen().length > 0 || netmapWatch.linger !== 0;
}

// Keep `map.inView`, its parts that are on the screen: the stage, and whatever else its owner has the observer watch.
function netmapObserve(map) {
  const observer = new IntersectionObserver((entries) => {
    const before = map.inView.size > 0;
    for (const { target, isIntersecting } of entries) {
      if (isIntersecting) map.inView.add(target);
      else map.inView.delete(target);
    }
    const now = map.inView.size > 0;
    if (now === before) return;
    if (now) netmapDraw(map, true); // what it missed meanwhile, filters too
    netmapSync();
  });
  observer.observe(map.stage);
  return observer;
}

// Look again, and tell the server if the page's answer changed.
function netmapSync() {
  const seen = netmapOnScreen().length > 0;
  const toReturnTo = [...netmapState.maps].some((map) => map.here());
  if (seen || document.hidden || !toReturnTo) {
    clearTimeout(netmapWatch.linger);
    netmapWatch.linger = 0;
  } else if (netmapWatch.seen && !netmapWatch.linger) {
    netmapWatch.linger = setTimeout(() => {
      netmapWatch.linger = 0;
      netmapSync();
    }, NETMAP_LINGER);
  }
  netmapWatch.seen = seen;
  netmapReport();
  if (!netmapWatch.fresh || (netmapOpen() && !document.hidden)) return;
  netmapWatch.fresh = false;
  paintHubAir(); // the hub cards' timers go: they would run on from an old key-up
}

// A new socket starts with the map closed: ask again if the page counts. The server then sends the map as it is now.
function netmapResume() {
  netmapWatch.fresh = false;
  netmapReport(true);
}
