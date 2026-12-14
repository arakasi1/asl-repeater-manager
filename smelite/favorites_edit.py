"""Fork feature (favorites Edit list): rename, move, add a Heading and remove one entry of a favorites list, and on a
site with node roles change the section it is in (``show_on``).

An entry is named by its section and its place among that section's entries, as the page lists them. That is safe
only because every change is checked against the file's version first (``favorites_version``). Each function takes
the parsed list and returns a new one; ``save_file`` writes it back in the Supermon ``label[]`` / ``cmd[]`` format.
Commands are never changed: a Heading is a label with an empty command, and a command that isn't a link is kept as
it is, like a Heading's.
"""

from __future__ import annotations

from .favorites import GENERAL, Favorite

MOVES = {"up": -1, "down": 1}


def clean_label(label: object) -> str:
    """A label on one line, so it can't add a line of its own to the file. ValueError when it's empty."""
    text = " ".join(str(label or "").split())
    if not text:
        raise ValueError("a name is required")
    return text


def _place(items: list[Favorite], section: object, at: object) -> int:
    """The index in ``items`` of the section's entry number ``at`` (from 0). ValueError when there is none."""
    if not isinstance(section, str) or not isinstance(at, int) or isinstance(at, bool) or at < 0:
        raise ValueError("favorite was not found")
    places = [index for index, item in enumerate(items) if item.section == section]
    if at >= len(places):
        raise ValueError("favorite was not found")
    return places[at]


def target(item: Favorite) -> str:
    """What the action log names an entry by: its node, or a Heading's label."""
    return item.node or item.label


def rename_entry(items: list[Favorite], section: object, at: object, label: object) -> tuple[list[Favorite], Favorite]:
    """The list with the entry's label changed, and the entry as it was."""
    index = _place(items, section, at)
    items = list(items)
    old = items[index]
    items[index] = Favorite(clean_label(label), old.cmd, old.node, old.section, old.listed)
    return items, old


def move_entry(items: list[Favorite], section: object, at: object, move: object) -> tuple[list[Favorite], Favorite]:
    """The list with the entry moved one place up or down its section; unchanged (the same list) at the section's end."""
    if move not in MOVES:
        raise ValueError("move must be up or down")
    index = _place(items, section, at)
    entry = items[index]
    try:
        other = _place(items, section, at + MOVES[move])
    except ValueError:
        return items, entry
    items = list(items)
    items[index], items[other] = items[other], items[index]
    return items, entry


def show_on(items: list[Favorite], section: object, at: object, to: str) -> tuple[list[Favorite], Favorite]:
    """Fork feature (per-node favorites, arakasi1/sm-elite#136): the list with the entry moved to the end of section
    ``to``, written as a ``label[]`` / ``cmd[]`` entry there; unchanged (the same list) when it is already in ``to``."""
    index = _place(items, section, at)
    entry = items[index]
    if entry.section == to:
        return items, entry
    return [*items[:index], *items[index + 1:], Favorite(entry.label, entry.cmd, entry.node, to)], entry


def add_heading(items: list[Favorite], label: object, section: str = GENERAL) -> tuple[list[Favorite], Favorite]:
    """The list with a Heading (a label with an empty command) at the end of ``section``, and the Heading."""
    heading = Favorite(clean_label(label), "", None, section)
    return [*items, heading], heading


def remove_entry(items: list[Favorite], section: object, at: object) -> tuple[list[Favorite], Favorite]:
    """The list without the entry, which may be a Heading, and the entry."""
    index = _place(items, section, at)
    return items[:index] + items[index + 1:], items[index]
