"""Fork feature (theme reset, arakasi1/sm-elite#170): an admin puts every browser back on the site default once.

A theme pick lives in the browser that made it, where the server can't reach
it. So the server only keeps when the last reset was, as the ``theme_reset``
setting in ``smelite.db``, and the startup data carries it. Each browser
remembers the last one it applied and drops its pick when it is sent a newer
one (``web/js/theme-reset.js``).
"""

from __future__ import annotations

import re
import time
from typing import Any

SETTING = "theme_reset"
# The browser compares moments as numbers, which hold 15 digits exactly.
MOMENT = re.compile(r"[1-9][0-9]{0,14}")


def last(auth: Any) -> int | None:
    """When the last reset was (Unix seconds), or None when there has been none, or the stored value isn't a moment."""
    raw = auth.get_setting(SETTING) or ""
    return int(raw) if MOMENT.fullmatch(raw) else None


def reset(auth: Any) -> int:
    """Record a reset now and return its moment, always later than the last one's.

    Two in one second, or one after the clock was set back, must still count in a browser that applied the last. It
    is the time rather than a count, so that a reset made after an older backup was restored is later than those the
    backup doesn't know of.
    """
    at = max(int(time.time()), (last(auth) or 0) + 1)
    auth.set_setting(SETTING, str(at))
    return at
