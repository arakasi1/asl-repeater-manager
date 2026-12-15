"""Fork feature (site logo, arakasi1/sm-elite#156): the site's own logo, shown left of its name in the header.

The logo is two settings in ``smelite.db``, so a settings backup carries it
with the site theme, and restoring one made without a logo takes the logo away:
``site_logo``, the version the page asks for it by, and ``site_logo_image``,
the file as base64. Every page load reads the version, so it is kept apart from
the image.

What the file is comes from its content (``image_type.py``), never from its name
or the type the browser sent, and is looked at again each time it is served. A
restored backup's settings were never checked: whatever they hold that isn't a
logo reads as no logo.
"""

from __future__ import annotations

import base64
import hashlib
import re
import sqlite3
from typing import Any

from .image_type import image_type

VERSION = "site_logo"
IMAGE = "site_logo_image"
VERSION_RE = re.compile(r"[0-9a-f]{12}")
MAX_BYTES = 1024 * 1024
MAX_STORED = (MAX_BYTES + 2) // 3 * 4  # as base64
# SVG is left out on purpose: it can carry scripts.
ALLOWED = "use a PNG, JPEG or WebP image of at most 1 MB"


def _stored(auth: Any, key: str) -> str:
    """The setting's text, or "" when there is none. A restored one may be bytes, or text SQLite can't decode."""
    try:
        value = auth.get_setting(key)
    except sqlite3.OperationalError:
        return ""
    return value if isinstance(value, str) else ""


def version(auth: Any) -> str | None:
    """The stored logo's version, which changes with the image, or None when the site has no logo."""
    found = _stored(auth, VERSION)
    return found if VERSION_RE.fullmatch(found) else None


def load(auth: Any) -> tuple[str, bytes] | None:
    """The logo's image type and bytes, or None when the site has none that may be served."""
    if version(auth) is None:
        return None
    stored = _stored(auth, IMAGE)
    if len(stored) > MAX_STORED:
        return None
    try:
        data = base64.b64decode(stored, validate=True)
    except ValueError:
        return None
    kind = image_type(data)
    return None if kind is None or len(data) > MAX_BYTES else (kind, data)


def check_size(size: int) -> None:
    """Raise ValueError when a file of ``size`` bytes is too large for a logo."""
    if size > MAX_BYTES:
        raise ValueError(f"that file is too large: {ALLOWED}")


def save(auth: Any, data: bytes) -> str:
    """Make ``data`` the site's logo and return its image type. Raises ValueError for anything that isn't allowed."""
    check_size(len(data))
    kind = image_type(data)
    if kind is None:
        raise ValueError(f"that file can't be the site logo: {ALLOWED}")
    auth.set_setting(IMAGE, base64.b64encode(data).decode("ascii"))
    auth.set_setting(VERSION, hashlib.sha256(data).hexdigest()[:12])
    return kind


def remove(auth: Any) -> None:
    """Take the logo away; the page is then the stock one."""
    auth.set_setting(VERSION, None)
    auth.set_setting(IMAGE, None)
