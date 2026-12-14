// Fork feature (favorites version check, arakasi1/sm-elite#130). The
// favorites file is shared by the whole site, so every change sends the
// version of the file this page loaded. The server refuses a change made from
// an old copy with a 409 (someone else changed the list, or an admin edited the
// raw file); the list then reloads so the user can try again.
//
// Loaded before app.js; uses its globals (api, state, loadFavorites,
// showResult) only when called.

const FAVORITES_CHANGED = "The favorites list changed since you loaded it, so it has been reloaded. Try again.";

// Sends one change to the current file and reloads the list. False when the
// change was refused because the file had changed; other errors are thrown.
async function changeFavorites(method, body) {
  try {
    await api("/api/favorites", { method, body: { ...body, file: state.favFile, version: state.favVersion } });
  } catch (error) {
    if (error.status !== 409) throw error;
    await loadFavorites(state.favFile);
    showResult("Favorites", FAVORITES_CHANGED);
    return false;
  }
  await loadFavorites(state.favFile);
  return true;
}
