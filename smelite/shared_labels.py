"""Our nodes that share a label, told apart by a suffix (fork feature, arakasi1/sm-elite#168).

Two repeaters on one hill often have the same label. ``display_labels`` gives
each of them a label of its own to show: "Ridge Hill .94" and "Ridge Hill .75",
by the decimals of their frequencies. Everything that shows a node's name uses
it, except where the page shows what the suffix says beside the name
(``labelBesideFrequency`` in network.js, which reads the suffix's form); the
label itself stays as ``nodes.ini`` has it.
"""

from __future__ import annotations

import re
from collections import Counter

from .config import NodeInfo, Settings

DECIMAL = re.compile(r"[0-9]*\.[0-9]+")


def display_labels(settings: Settings) -> dict[str, str]:
    """The label to show for each of our nodes that shares its own with another one, case and spacing ignored.

    Empty on a site with no roles, where the page shows labels as they are written.
    """
    if not settings.has_roles():
        return {}
    labeled = {node: info for node in settings.monitored_ids() if (info := settings.node_info(node)).label}
    uses = Counter(_key(info.label) for info in labeled.values())
    # Each node's suffixes, best first. Those that still read the same move on to their next one, and the last, the
    # node's number, is its own. A label nobody shares never moves, but a suffixed one may not read like it either.
    suffixes = {node: _suffixes(node, info, settings.site_tag) for node, info in labeled.items() if uses[_key(info.label)] > 1}
    alone = Counter(key for key, count in uses.items() if count == 1)
    while True:
        shown = {node: labeled[node].label + left[0] for node, left in suffixes.items()}
        taken = alone + Counter(map(_key, shown.values()))
        clashing = [node for node, text in shown.items() if taken[_key(text)] > 1 and len(suffixes[node]) > 1]
        if not clashing:
            return shown
        for node in clashing:
            suffixes[node] = suffixes[node][1:]


def _key(label: str) -> str:
    return "".join(label.split()).casefold()


def _suffixes(node: str, info: NodeInfo, site_tag: str) -> list[str]:
    """Short frequency (" .94"), whole frequency (" 146.94"), tag (" · VRA") and number (" · 1990"), without those it lacks."""
    found = []
    if decimal := DECIMAL.search(info.frequency):
        whole, _, decimals = decimal[0].partition(".")
        decimals = decimals.rstrip("0")
        # 147.000 has no decimals left to go by, so it starts with the whole number.
        found = [f" .{decimals}", f" {whole}.{decimals}"] if decimals else [f" {whole}"] if whole else []
    # As on the page: the site's tag is for its own hubs, repeaters and bridges.
    if tag := info.operator or (site_tag if info.role else ""):
        found.append(f" · {tag}")
    return [*found, f" · {node}"]
