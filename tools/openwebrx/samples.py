"""Makes the made-up radios' samples: one loop for each band in bands.py, as the unsigned 8-bit I/Q that rtl_tcp carries.

    python3 samples.py DIR [--m17 FILE]

Writes DIR/<center>-<rate>.iq. --m17 is a transmission's baseband from m17-mod (48,000 16-bit samples a second);
without it the M17 signal is left out. Needs numpy. The noise is seeded, so every run writes the same bytes.
"""

import argparse
import sys
from pathlib import Path

import numpy as np

import dmr
from bands import LOOP_SECONDS, NOISE_POWER, RADIOS, Band, Signal

BASE_RATE = 96_000  # of one signal, before it is moved to its place in the band
FM_DEVIATION = 3000.0
M17_OUTER, M17_LEVEL = 2400.0, 21_500.0  # the outer symbols' deviation, and where m17-mod writes them


def frequency_shift(signal: Signal, seconds: np.ndarray, m17: np.ndarray | None) -> np.ndarray:
    """How far from its frequency the signal is at each moment, in Hz."""
    if signal.kind == "fm":
        return FM_DEVIATION * np.cos(2 * np.pi * signal.tone * seconds)
    shift = np.zeros(len(seconds))
    if signal.kind == "carrier":
        return shift
    first, last = (int(part * len(seconds)) for part in signal.on)
    if signal.kind == "dmr":
        call = dmr.call(last - first, BASE_RATE)
    else:
        call = np.repeat(m17, BASE_RATE // 48_000) * M17_OUTER / M17_LEVEL
    call = call[:last - first]
    shift[first:first + len(call)] = call
    return shift


def samples(band: Band, m17: np.ndarray | None) -> np.ndarray:
    """One loop of the band, signals and noise, as bytes of I and Q in turn."""
    size = band.rate * LOOP_SECONDS
    spectrum = np.zeros(size, dtype=np.complex64)
    small = BASE_RATE * LOOP_SECONDS
    seconds = np.arange(small) / BASE_RATE
    for signal in band.signals:
        if signal.kind == "m17" and m17 is None:
            print(f"no M17 baseband: {signal.name} is left out", file=sys.stderr)
            continue
        phase = 2 * np.pi * np.cumsum(frequency_shift(signal, seconds, m17)) / BASE_RATE
        wave = 10 ** (signal.power / 20) * np.exp(1j * phase)
        wave[(seconds < signal.on[0] * LOOP_SECONDS) | (seconds >= signal.on[1] * LOOP_SECONDS)] = 0
        # Its bins, put down around its place in the band's spectrum: an exact change of rate and frequency in one.
        bins = np.fft.fftfreq(small, 1 / small).astype(int) + (signal.freq - band.center) * LOOP_SECONDS
        spectrum[bins % size] += np.fft.fft(wave) * (size / small)
    out = np.fft.ifft(spectrum)
    noise = np.random.default_rng(band.center).normal(0, 10 ** (NOISE_POWER / 20) / np.sqrt(2), 2 * size)
    pairs = np.empty(2 * size)
    pairs[0::2], pairs[1::2] = out.real, out.imag
    return np.clip(np.round((pairs + noise) * 127.5 + 127.5), 0, 255).astype(np.uint8)


def main() -> None:
    """Write every band's file."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("dir", type=Path)
    parser.add_argument("--m17", type=Path)
    args = parser.parse_args()
    m17 = np.fromfile(args.m17, "<i2").astype(float) if args.m17 else None
    for radio in RADIOS.values():
        for band in radio.bands.values():
            samples(band, m17).tofile(args.dir / f"{band.center}-{band.rate}.iq")


if __name__ == "__main__":
    main()
