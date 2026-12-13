"""Fork feature (repeater tone): a repeater's access tone, as the page shows it.

A tone is CTCSS ("PL"), a frequency in hertz with at most one decimal place
between 67.0 and 254.1, the standard tones' range ("100" and "100.0" are both
"100.0"), or DCS, a "D" and three octal digits ("d023" is "D023"). Anything
else is no tone. The page shows "PL 100.0" or "DCS 023".

Tones are public, like a repeater's frequency. ``tone`` in nodes.ini sets one;
a directory of other people's nodes can fill the same field through ``clean``.
"""

from __future__ import annotations

import logging
import re

log = logging.getLogger("smelite")

CTCSS = re.compile(r"([0-9]{2,3})(?:\.([0-9]))?")
DCS = re.compile(r"[Dd]([0-7]{3})")
CTCSS_LOWEST = 67.0
CTCSS_HIGHEST = 254.1


def clean(value: str) -> str:
    """The tone in its served form ("100.0" or "D023"), or "" when ``value`` isn't one."""
    value = value.strip()
    match = CTCSS.fullmatch(value)
    if match:
        hertz = f"{int(match[1])}.{match[2] or 0}"
        return hertz if CTCSS_LOWEST <= float(hertz) <= CTCSS_HIGHEST else ""
    match = DCS.fullmatch(value)
    if match:
        return f"D{match[1]}"
    return ""


def parse_setting(value: str, section: str) -> str:
    """``tone`` in nodes.ini section ``section``: the served tone, or "" with a warning when it isn't one."""
    value = value.strip()
    tone = clean(value)
    if value and not tone:
        log.warning("nodes.ini [%s]: ignoring tone = %s (expected a CTCSS tone like 100.0 or a DCS code like D023)",
                    section, value)
    return tone
