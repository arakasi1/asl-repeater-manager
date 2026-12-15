"""Fork feature (site logo, arakasi1/sm-elite#156): telling a PNG, JPEG or WebP from a file that only starts like one."""

import base64
import random
import struct
import unittest
import zlib

from smelite.image_type import TYPES, image_type

# Real images, 2 by 3 pixels, written by an image library.
IMAGES = {
    ("image/png", "plain"): base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAIAAAADCAIAAAA2iEnWAAAAFElEQVR4nGOsiDrBwMDAxMDAgKAAHnIBoKnoP44AAAAASUVORK5CYII="
    ),
    ("image/png", "with a text chunk"): base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAIAAAADCAIAAAA2iEnWAAAACnRFWHRUaXRsZQBMb2dv76S2TAAAABRJREFUeJxjrIg6wcDAwMTAwICgAB5y"
        "AaCp6D+OAAAAAElFTkSuQmCC"
    ),
    ("image/jpeg", "baseline"): base64.b64decode(
        "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAP//////////////////////////////////////////////////////////////////////////"
        "////////////wAALCAADAAIBAREA/8QAFAABAAAAAAAAAAAAAAAAAAAAAf/EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AH//Z"
    ),
    ("image/jpeg", "progressive, with Exif"): base64.b64decode(
        "/9j/4AAQSkZJRgABAQAAAQABAAD/4QAoRXhpZgAATU0AKgAAAAgAAQEOAAIAAAAFAAAAGgAAAABMb2dvAAD/2wBDAP//////////////////"
        "////////////////////////////////////////////////////////////////////wgALCAADAAIBAREA/8QAFAABAAAAAAAAAAAAAAAA"
        "AAAAAf/aAAgBAQAAAAE//8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABBQJ//8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQAGPwJ/"
        "/8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABPyF//9oACAEBAAAAEP8A/8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABPxB//9k="
    ),
    ("image/webp", "lossy"): base64.b64decode(
        "UklGRi4AAABXRUJQVlA4ICIAAABwAQCdASoCAAMABUB8JaACdAFAAAD+y7fxd7CN+TIQAAAA"
    ),
    ("image/webp", "lossless"): base64.b64decode(
        "UklGRi4AAABXRUJQVlA4TCEAAAAvAYAAEA9wAay9I8i22XZ/rHt96z/YDwoBBEBBE9H/6AEA"
    ),
    ("image/webp", "with transparency"): base64.b64decode(
        "UklGRlYAAABXRUJQVlA4WAoAAAAQAAAAAQAAAgAAQUxQSAcAAAAA/1paWlpaAFZQOCAoAAAAcAEAnQEqAgADAAVAfCWoAnQBdQAA/svn+jCT"
        "8X3x+TOH/b351oUAAA=="
    ),
    ("image/webp", "with Exif"): base64.b64decode(
        "UklGRmgAAABXRUJQVlA4WAoAAAAIAAAAAQAAAgAAVlA4ICIAAABwAQCdASoCAAMABUB8JaACdAFAAAD+y7fxd7CN+TIQAAAARVhJRiAAAABN"
        "TQAqAAAACAABAQ4AAgAAAAUAAAAaAAAAAExvZ28AAA=="
    ),
    ("image/webp", "animated"): base64.b64decode(
        "UklGRpoAAABXRUJQVlA4WAoAAAACAAAAAQAAAgAAQU5JTQYAAAAAAAAAAABBTk1GMAAAAAAAAAAAAAEAAAIAADIAAAJWUDggGAAAADABAJ0B"
        "KgIAAwAMwM4lpAADcAD+1CwAAEFOTUY2AAAAAAAAAAAAAQAAAgAAMgAAAFZQOCAeAAAANAEAnQEqAgADAAAAziWgAANwAP6XF/BrvSfCFAAA"
    ),
}
PNG = IMAGES["image/png", "plain"]
JPEG = IMAGES["image/jpeg", "baseline"]
WEBP = IMAGES["image/webp", "lossy"]


def chunk(kind, body):
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def png(width=2, height=3, *, pixels=True, end=True):
    """A PNG of the given size, with or without its pixels and its end."""
    header = chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    return PNG[:8] + header + (chunk(b"IDAT", b"pixels") if pixels else b"") + (chunk(b"IEND", b"") if end else b"")


def jpeg(height=3, width=2, *, size=True, scan=True, end=True):
    """The outline of a JPEG, with or without the segment that holds its size, its pixels and its end."""
    frame = b"\xff\xc0\x00\x0b\x08" + struct.pack(">HH", height, width) + b"\x01\x01\x11\x00"
    pixels = b"\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00" + b"\x12\xff\x00\x34\xff\xd0\x56"
    return b"\xff\xd8" + (frame if size else b"") + (pixels if scan else b"") + (b"\xff\xd9" if end else b"")


def webp(*chunks, size=None):
    body = b"WEBP" + b"".join(kind + struct.pack("<I", len(data)) + data + b"\0" * (len(data) % 2) for kind, data in chunks)
    return b"RIFF" + struct.pack("<I", len(body) if size is None else size) + body


VP8 = b"\x00\x00\x00\x9d\x01\x2a" + struct.pack("<HH", 2, 3)
VP8X = bytes(10)


class ImageTypeTests(unittest.TestCase):
    def test_a_real_image_is_known_by_its_type(self):
        for (kind, what), data in IMAGES.items():
            self.assertEqual(image_type(data), kind, what)
        self.assertEqual({kind for kind, _ in IMAGES}, set(TYPES))

    def test_bytes_after_the_end_of_a_real_image_dont_matter(self):
        # Some cameras and editors leave a preview or notes there.
        for (kind, what), data in IMAGES.items():
            for extra in (b"\0", b"notes", b"\xff\xd8\xff" * 9, data):
                self.assertEqual(image_type(data + extra), kind, what)

    def test_the_outlines_these_tests_break_are_accepted_whole(self):
        self.assertEqual((image_type(png()), image_type(jpeg()), image_type(webp((b"VP8 ", VP8)))), TYPES)
        self.assertEqual(image_type(webp((b"VP8X", VP8X), (b"VP8 ", VP8))), "image/webp")

    def test_a_file_that_only_starts_like_an_image_is_not_one(self):
        svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
        for data in (b"", svg, b"\xff\xd8\xff" + svg, b"\xff\xd8\xff" + svg + b"\xff\xd9", b"RIFF0000WEBPVP8 hello text",
                     PNG[:16], PNG[:8] + svg, PNG[:33] + svg, PNG[:33] + svg + PNG[-12:], b"GIF89a" + bytes(40), b"<html>" + PNG):
            self.assertIsNone(image_type(data), data)

    def test_an_image_cut_short_is_not_one(self):
        for (_, what), data in IMAGES.items():
            for length in range(len(data)):
                self.assertIsNone(image_type(data[:length]), f"{what}, {length} of {len(data)} bytes")

    def test_a_png_needs_a_size_pixels_and_an_end(self):
        for data in (png(width=0), png(height=0), png(pixels=False), png(end=False)):
            self.assertIsNone(image_type(data))

    def test_a_jpeg_needs_a_size_pixels_and_an_end(self):
        for data in (jpeg(height=0), jpeg(width=0), jpeg(size=False), jpeg(scan=False), jpeg(end=False)):
            self.assertIsNone(image_type(data))

    def test_a_webp_needs_a_size_that_fits_and_an_image_in_it(self):
        whole = webp((b"VP8 ", VP8))
        for data in (
            webp((b"VP8 ", VP8), size=len(whole)),  # says it is longer than the file
            webp((b"VP8 ", VP8), size=12),  # ends inside its first chunk
            webp((b"VP8 ", b"\x01" + VP8[1:])),  # no key frame
            webp((b"VP8 ", VP8[:3] + b"\0\0\0" + VP8[6:])),  # no start code
            webp((b"VP8 ", VP8[:6] + bytes(4))),  # 0 by 0
            webp((b"VP8L", b"\x00\x01\x80\x00\x00")),  # no signature
            webp((b"VP8X", VP8X)), webp((b"VP8X", VP8X), (b"EXIF", b"notes")),  # a header and no image
            webp((b"EXIF", b"notes"), (b"VP8 ", VP8)), webp(),  # doesn't start with an image or its header
        ):
            self.assertIsNone(image_type(data), data)

    def test_damaged_files_never_raise(self):
        chance = random.Random(156)
        for data in IMAGES.values():
            for _ in range(400):
                damaged = bytearray(data)
                for _ in range(chance.randint(1, 8)):
                    damaged[chance.randrange(len(damaged))] = chance.choice((0, 0x7F, 0xFF, chance.randrange(256)))
                self.assertIn(image_type(bytes(damaged)), (None, *TYPES))


if __name__ == "__main__":
    unittest.main()
