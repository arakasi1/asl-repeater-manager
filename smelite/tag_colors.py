"""Fork feature (site tag colours, arakasi1/sm-elite#101): a colour for each site tag, from config.

``[site] site_tag_colors = TAG:#rrggbb, ...`` colours a site tag on the page:
the site's own ``site_tag`` or a partner's ``operator`` tag. A tag without a
colour stays neutral. The page draws the colour as the tag's fill, with ink
picked for contrast, so any colour stays readable in every theme.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Iterable

log = logging.getLogger("smelite")

COLOR = re.compile(r"#(?:[0-9a-f]{3}|[0-9a-f]{6})")


def parse(value: str) -> dict[str, str]:
    """``TAG:#rrggbb`` entries, comma-separated, as {tag: "#rrggbb"}; a bad entry is left out with a warning."""
    colors: dict[str, str] = {}
    for entry in value.split(","):
        if not entry.strip():
            continue
        tag, _, color = (part.strip() for part in entry.partition(":"))
        color = color.lower()
        if not tag or not COLOR.fullmatch(color):
            log.warning("[site] site_tag_colors: ignoring %r (expected TAG:#rrggbb)", entry.strip())
            continue
        if len(color) == 4:
            color = "#" + "".join(digit * 2 for digit in color[1:])
        colors[tag] = color
    return colors


def carried(colors: dict[str, str], nodes: Iterable[dict[str, Any]]) -> dict[str, str]:
    """The colours of the tags these startup-data nodes carry (``site_tag`` or ``operator``)."""
    tags = {node.get(key) for node in nodes for key in ("site_tag", "operator")}
    return {tag: color for tag, color in colors.items() if tag in tags}
