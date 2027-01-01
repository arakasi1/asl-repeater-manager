"""One made-up DMR call, as a repeater sends it: N0APP (made-up ID 1999001) on talkgroup 64999, slot 1, color code 1.

Written from the air interface's standard, ETSI TS 102 361-1 and -2, so that the Web SDR has a digital call to decode: a
header, voice frames with the call's details and the talker's name among them, and an end. Slot 2 is idle.
"""

import numpy as np

SOURCE, TALKGROUP, ALIAS, COLOR = 1_999_001, 64_999, "N0APP Pat", 1
OUTER_HZ = 1944.0  # the deviation of the outer symbols; the inner ones have a third of it
SYMBOLS_PER_SECOND = 4800

DATA_SYNC, VOICE_SYNC = 0xDFF57D75DF5D, 0x755FD7DF75F7
VOICE_HEADER, TERMINATOR, IDLE = 1, 2, 9  # data types
TEST_TONE = 0xCEA8FE83ACC458200A  # a 20 ms voice frame: the vocoder's test tone, 1031 Hz

Bits = list[int]


def bits(value: int, count: int) -> Bits:
    """The value's bits, highest first."""
    return [value >> place & 1 for place in reversed(range(count))]


def parity(data: Bits, *taps: str) -> Bits:
    """A check bit for each tap list, which names the data bits it covers in base 16."""
    return [sum(data[int(place, 16)] for place in tap) % 2 for tap in taps]


def cyclic(data: Bits, polynomial: int) -> Bits:
    """The data, its remainder by the polynomial and a last bit that makes the count of ones even."""
    degree = polynomial.bit_length() - 1
    rest = int("".join(map(str, data)), 2) << degree
    while rest.bit_length() > degree:
        rest ^= polynomial << rest.bit_length() - degree - 1
    code = data + bits(rest, degree)
    return code + [sum(code) % 2]


def hamming15(data: Bits) -> Bits:
    """11 bits and their 4 check bits."""
    return data + parity(data, "0123578", "1234689", "234579a", "012467a")


def times(a: int, b: int) -> int:
    """The product of two bytes in the field the call details' check bytes are made in."""
    product = 0
    while b:
        product ^= a * (b & 1)
        a = a << 1 ^ (0x11D if a & 0x80 else 0)
        b >>= 1
    return product


def check_bytes(data: bytes, mask: int) -> bytes:
    """The three Reed-Solomon bytes after the call's details; the mask tells a header from an end."""
    rest = [0, 0, 0]
    for byte in data:
        lead = byte ^ rest[0]
        rest = [rest[1] ^ times(lead, 0x0E), rest[2] ^ times(lead, 0x38), times(lead, 0x40)]
    return bytes(byte ^ mask for byte in rest)


def data_burst(kind: int, content: bytes) -> Bits:
    """A burst that carries 12 bytes: header, end or idle."""
    spread = [0] * 196
    content_bits = [0, 0, 0] + bits(int.from_bytes(content, "big"), 96)
    for row in range(9):
        spread[row * 15 + 1:row * 15 + 16] = hamming15(content_bits[row * 11:row * 11 + 11])
    for column in range(1, 16):
        spread[column + 135::15] = parity(spread[column:column + 135:15], "01356", "012467", "0123578", "02458")
    sent = [0] * 196
    for place, bit in enumerate(spread):
        sent[place * 181 % 196] = bit
    slot_type = cyclic(bits(COLOR, 4) + bits(kind, 4), 0xC75)
    return sent[:98] + slot_type[:10] + bits(DATA_SYNC, 48) + slot_type[10:] + sent[98:]


def embedded(details: bytes) -> list[Bits]:
    """Nine bytes of details as the four pieces that go in the middle of voice bursts."""
    content, check = bits(int.from_bytes(details, "big"), 72), bits(sum(details) % 31, 5)
    rows = [content[:11], content[11:22]]
    rows += [content[22 + 10 * row:32 + 10 * row] + [check[row]] for row in range(5)]
    rows = [hamming15(row) + parity(row, "025689a") for row in rows]
    rows.append([sum(column) % 2 for column in zip(*rows)])
    sent = [bit for column in zip(*rows) for bit in column]
    return [sent[start:start + 32] for start in range(0, 128, 32)]


def voice_burst(middle: Bits) -> Bits:
    """60 ms of the test tone around the 48 bits in the middle."""
    voice = bits(TEST_TONE, 72) * 3
    return voice[:108] + middle + voice[108:]


def voice_bursts(details: bytes) -> list[Bits]:
    """Six voice bursts: the first has the sync, the next four the details."""
    bursts = [voice_burst(bits(VOICE_SYNC, 48))]
    for piece, place in zip([*embedded(details), [0] * 32], (1, 3, 3, 2, 0)):
        frame = cyclic(bits(COLOR, 4) + [0] + bits(place, 2), 0x139)
        bursts.append(voice_burst(frame[:8] + piece + frame[8:]))
    return bursts


def call(count: int, rate: int) -> np.ndarray:
    """The call as count samples of frequency shift in Hz, at rate samples a second."""
    group = bytes([0, 0, 0]) + TALKGROUP.to_bytes(3, "big") + SOURCE.to_bytes(3, "big")
    text = ALIAS.encode().ljust(13, b"\0")
    alias = [bytes([4, 0, 1 << 6 | len(ALIAS) << 1]) + text[:6], bytes([5, 0]) + text[6:]]
    ours = [data_burst(VOICE_HEADER, group + check_bytes(group, 0x96))] * 2
    end = [data_burst(TERMINATOR, group + check_bytes(group, 0x99))] * 2
    wanted = int(count / rate / 0.06)  # one burst in each slot every 60 ms
    while len(ours) + 6 + len(end) <= wanted:
        ours += voice_bursts([group, *alias][(len(ours) - 2) // 6 % 3])
    ours += end
    idle = data_burst(IDLE, bytes(12))

    stream: Bits = []
    for burst in ours:
        for slot, content in enumerate((burst, idle)):
            head = [1, slot, 0, 0]
            head += parity(head, "012", "123", "013")
            # The head's bits are spread over the 24 between bursts.
            between = [0] * 24
            for place, bit in zip((0, 4, 8, 12, 14, 18, 22), head):
                between[place] = bit
            stream += between + content

    pairs = np.array(stream).reshape(-1, 2)
    levels = (1 - 2 * pairs[:, 0]) * (1 + 2 * pairs[:, 1]) * OUTER_HZ / 3
    step = rate // SYMBOLS_PER_SECOND
    spaced = np.zeros(len(levels) * step)
    spaced[::step] = levels
    return np.convolve(spaced, root_raised_cosine(step), "same")[:count]


def root_raised_cosine(step: int, rolloff: float = 0.2, reach: int = 8) -> np.ndarray:
    """The standard's pulse shape, reach symbols to each side; a matching filter gives the levels back unchanged."""
    time = np.arange(-reach * step, reach * step + 1) / step
    with np.errstate(divide="ignore", invalid="ignore"):
        pulse = (np.sin(np.pi * time * (1 - rolloff)) + 4 * rolloff * time * np.cos(np.pi * time * (1 + rolloff))) / (
            np.pi * time * (1 - (4 * rolloff * time) ** 2))
    # The two places where the formula divides 0 by 0.
    pulse[time == 0] = 1 - rolloff + 4 * rolloff / np.pi
    turn = np.pi / (4 * rolloff)
    pulse[np.isclose(np.abs(time), 1 / (4 * rolloff))] = rolloff / np.sqrt(2) * (
        (1 + 2 / np.pi) * np.sin(turn) + (1 - 2 / np.pi) * np.cos(turn))
    return pulse
