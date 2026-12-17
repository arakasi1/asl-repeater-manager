// Fork feature (network map, arakasi1/sm-elite#117) and fork fix (favorites on
// demand, #118). The server does some work only while a page shows its result,
// so the page tells it over the live connection whether it shows it:
// {action, [key]: true or false}. It sends only when that changes, and again on
// each new connection, which the server starts as not shown. A page in a
// background tab shows nothing, so each report asks again when the tab's
// visibility changes.
//
// Loaded before the files that use it (netmap-watch.js, favorites-shown.js); uses
// app.js's state only when called.

// A report for one action: shown() says whether the page shows it, leaving the tab's visibility to this.
// Returns send(fresh), which sends the answer when it changed; pass fresh after a new connection.
function shownReport(action, key, shown) {
  let sent = false;
  const send = (fresh = false) => {
    if (fresh) sent = false;
    const now = document.visibilityState === "visible" && Boolean(shown());
    if (now === sent || state.socket?.readyState !== WebSocket.OPEN) return;
    state.socket.send(JSON.stringify({ action, [key]: now }));
    sent = now;
  };
  document.addEventListener("visibilitychange", () => send());
  return send;
}
