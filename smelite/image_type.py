"""Fork feature (site logo, arakasi1/sm-elite#156): whether a file is a whole PNG, JPEG or WebP, from its content.

The first bytes alone are easy to put in front of anything, so each format is
followed from its start to its end: its parts are where they say they are, the
image has a size, and it has pixels. The pixels aren't decoded, so a damaged
image can still pass. Bytes after the end are left alone, since some cameras
and editors put a preview or notes there.

Nothing here raises, whatever the file holds: a slice past the end of the data
is short or empty, and reads as a number that fails a check. Every step moves
forward, so the work is bounded by the file's size.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

# A JPEG marker. FF 00 and the restart markers FF D0 to FF D7 are part of the pixels.
JPEG_MARKER = re.compile(rb"\xff([\xc0-\xcf\xd8-\xfe])")
# Start of frame, which holds the size; C4, C8 and CC in the same range are something else.
JPEG_FRAMES = frozenset(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}
JPEG_END, JPEG_SCAN = 0xD9, 0xDA


def image_type(data: bytes) -> str | None:
    """The type of the image that ``data`` holds, one of ``TYPES``, or None when it isn't one."""
    return next((kind for kind, holds in CHECKS.items() if holds(data)), None)


def _is_png(data: bytes) -> bool:
    if not data.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR"):
        return False
    if not _number(data, 16, 4) or not _number(data, 20, 4):
        return False
    pixels, at = False, 8
    while at + 12 <= len(data):  # a chunk: length, kind, body, checksum
        kind, at = data[at + 4:at + 8], at + 12 + _number(data, at, 4)
        pixels = pixels or kind == b"IDAT"
        if kind == b"IEND":
            return pixels and at <= len(data)
    return False


def _is_jpeg(data: bytes) -> bool:
    if not data.startswith(b"\xff\xd8\xff"):
        return False
    sized, pixels, at = False, False, 2
    while found := JPEG_MARKER.search(data, at):
        marker, at = found[1][0], found.end()
        if marker == JPEG_END:
            return sized and pixels
        if marker in JPEG_FRAMES:  # length, precision, height, width
            if not _number(data, at + 3, 2) or not _number(data, at + 5, 2):
                return False
            sized = True
        pixels = pixels or marker == JPEG_SCAN
        at += _number(data, at, 2)
    return False


def _is_webp(data: bytes) -> bool:
    end = 8 + _number(data, 4, 4, "little")
    if not data.startswith(b"RIFF") or data[8:12] != b"WEBP" or end > len(data):
        return False
    chunks = _webp_chunks(data, end)
    first = next(chunks, None)
    if first is None or first[0] != b"VP8X":
        return first is not None and _is_webp_image(*first)
    # The extended header says what follows: color profile, transparency, animation, then the image or its frames.
    return len(first[1]) >= 10 and any(kind == b"ANMF" and len(body) > 24 or _is_webp_image(kind, body) for kind, body in chunks)


def _webp_chunks(data: bytes, end: int) -> Iterator[tuple[bytes, bytes]]:
    """Each chunk's kind and the start of its body, up to the first one that doesn't fit."""
    at = 12
    while at + 8 <= end:
        size = _number(data, at + 4, 4, "little")
        if at + 8 + size > end:
            return
        yield data[at:at + 4], data[at + 8:at + 8 + min(size, 32)]
        at += 8 + size + size % 2


def _is_webp_image(kind: bytes, body: bytes) -> bool:
    if kind == b"VP8 ":  # a key frame, its start code, then 14 bits each of width and height
        sized = _number(body, 6, 2, "little") & 0x3FFF and _number(body, 8, 2, "little") & 0x3FFF
        return len(body) >= 10 and not body[0] & 1 and body[3:6] == b"\x9d\x01\x2a" and bool(sized)
    # Its signature, then width and height less one, and a version of 0.
    return kind == b"VP8L" and len(body) >= 5 and body[0] == 0x2F and body[4] >> 5 == 0


def _number(data: bytes, at: int, size: int, order: str = "big") -> int:
    return int.from_bytes(data[at:at + size], order)


CHECKS = {"image/png": _is_png, "image/jpeg": _is_jpeg, "image/webp": _is_webp}
TYPES = tuple(CHECKS)
