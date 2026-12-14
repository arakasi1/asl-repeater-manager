"""Fork fix (favorites on demand, arakasi1/sm-elite#118): the live connections whose page shows favorites.

The favorites loop asks AllStarLink's stats API about each favorite, one
request per turn of the shared limiter. It used to run from start-up whether or
not anyone looked. Now each page reports over the socket (action
``favorites``) whether it shows favorites: on a site with node roles the Find &
favorites drawer is open, on a site without them an operator's page shows the
Favorites panel, and in both cases the tab is visible. The loop fetches only
while at least one connected page shows them, and parks on ``wait`` otherwise.

Who may count is ``limited_view.may_watch_favorites``: only operators and
admins, whose pages show favorites, under every ``public`` value. A viewer or
someone who isn't logged in never counts (arakasi1/sm-elite#124).
"""

from __future__ import annotations

import asyncio
from typing import Any


class FavoritesViewers:
    """The sockets showing favorites now; a set, so a page reporting twice counts once."""

    def __init__(self) -> None:
        self.sockets: set[Any] = set()
        self._wanted = asyncio.Event()

    def __bool__(self) -> bool:
        return bool(self.sockets)

    def show(self, ws: Any, showing: bool) -> None:
        """A page reported whether it shows favorites."""
        if showing:
            self.sockets.add(ws)
        else:
            self.sockets.discard(ws)
        self._changed()

    def drop(self, ws: Any) -> None:
        """A page left."""
        self.sockets.discard(ws)
        self._changed()

    async def wait(self) -> None:
        """Return once some page shows favorites."""
        await self._wanted.wait()

    def _changed(self) -> None:
        if self.sockets:
            self._wanted.set()
        else:
            self._wanted.clear()
