"""The made-up radios, bands and signals that tools/openwebrx.sh gives a real OpenWebRX+.

Everything that has to agree reads this: the samples (samples.py), the Web SDR's settings (settings.py) and what the
questions expect to see and hear (ask.py). Powers are in dB, where 0 is a signal that fills the radio's range.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Signal:
    """One signal in a band. kind: "fm" (a tone), "carrier", "m17" or "dmr" (a made-up call)."""

    name: str
    freq: int  # Hz
    kind: str
    tone: int = 0  # Hz, for "fm"
    power: float = -20.0
    on: tuple[float, float] = (0.0, 1.0)  # the part of each loop it is on the air; the whole loop for a steady one

    @property
    def steady(self) -> bool:
        """Whether it never leaves the air."""
        return self.on == (0.0, 1.0)


@dataclass(frozen=True)
class Band:
    """One profile of a radio. empty: a channel with nothing within 100 kHz of it."""

    name: str
    center: int
    rate: int
    start: int
    empty: int
    signals: tuple[Signal, ...]


@dataclass(frozen=True)
class Radio:
    """One radio, with its bands by profile id. The first is the one its schedule returns it to."""

    name: str
    port: int  # of its rtl_tcp server, inside the tool's own network
    bands: dict[str, Band]


# How long the samples run before they repeat. Every frequency below is a whole number of cycles in it, so the seam is silent.
LOOP_SECONDS = 8
NOISE_POWER = -26.0  # all of it, across the whole band

# Two signals sit 40 kHz above the center of their bands on purpose: a listener who doesn't tune again after a change of
# band or radio hears the other one's tone.
RADIOS = {
    "vhf": Radio("VHF", 1234, {
        "2m": Band("2 m", 146_900_000, 2_400_000, 146_940_000, 146_700_000, (
            Signal("steady FM", 146_940_000, "fm", tone=1000),
            Signal("keyed FM", 147_120_000, "fm", tone=600, on=(0.25, 0.625)),
            Signal("M17 call", 146_400_000, "m17", on=(0.125, 0.625)),
            Signal("DMR call", 147_600_000, "dmr", on=(0.125, 0.625)),
            Signal("weak carrier", 147_400_000, "carrier", power=-46.0),
        )),
        "70cm": Band("70 cm", 444_000_000, 2_048_000, 444_040_000, 443_700_000, (
            Signal("steady FM", 444_040_000, "fm", tone=700),
            Signal("steady carrier", 444_500_000, "carrier", power=-30.0),
        )),
    }),
    "uhf": Radio("UHF", 1235, {
        "70cm": Band("70 cm", 448_600_000, 1_024_000, 448_640_000, 448_400_000, (
            Signal("steady FM", 448_640_000, "fm", tone=1500),
            Signal("steady carrier", 448_900_000, "carrier", power=-30.0),
        )),
    }),
}

# The Web SDR's own bookmarks: a plain one, one in a text mode, one with markup in its name and one outside every band.
BOOKMARKS = (
    {"name": "Made-up repeater", "frequency": 146_940_000, "modulation": "nfm"},
    {"name": "Made-up packet", "frequency": 147_300_000, "modulation": "packet"},
    {"name": "<b>Markup</b> & \"quotes\"", "frequency": 146_580_000, "modulation": "nfm"},
    {"name": "Made-up digital", "frequency": 147_600_000, "modulation": "dmr"},
    {"name": "Made-up UHF", "frequency": 448_640_000, "modulation": "nfm"},
    {"name": "Out of every band", "frequency": 52_525_000, "modulation": "nfm"},
)
