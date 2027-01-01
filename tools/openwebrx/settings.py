"""Writes the settings of the OpenWebRX+ that tools/openwebrx.sh starts.

    python3 settings.py DIR SIGNALS_HOST [KEY=VALUE]...

KEY=VALUE changes one of OpenWebRX's own settings (fft_size=8192, fft_compression=none, max_clients=2).
"""

import json
import sys
from pathlib import Path

from bands import BOOKMARKS, RADIOS

# Everything about the site is made up, and nothing that asks the internet is on.
SETTINGS = {
    "version": 8,
    "receiver_name": "Made-up Web SDR",
    "receiver_location": "Nowhere",
    "receiver_asl": 0,
    "receiver_admin": "nobody@example.com",
    "receiver_gps": {"lat": 10.5, "lon": -40.5},
    "photo_title": "No picture",
    "photo_desc": "",
    "bandplan_region": 0,
    "digital_voice_dmr_id_lookup": False,
    "digital_voice_nxdn_id_lookup": False,
    "services_enabled": False,
    "report_clients": False,
    "report_radio": False,
}


def sdrs(host: str) -> dict:
    """The radios as OpenWebRX describes them. The first returns to its first band when nobody is connected."""
    return {
        key: {
            "name": radio.name,
            "type": "rtl_tcp",
            "remote": f"{host}:{radio.port}",
            "rf_gain": 0,
            "profiles": {
                profile: {
                    "name": band.name,
                    "center_freq": band.center,
                    "samp_rate": band.rate,
                    "start_freq": band.start,
                    "start_mod": "nfm",
                    "tuning_step": "5000",
                    "initial_squelch_level": -40,
                }
                for profile, band in radio.bands.items()
            },
            "scheduler": {"type": "static", "schedule": {"0000-0000": next(iter(radio.bands))}},
        }
        for key, radio in RADIOS.items()
    }


def value(text: str) -> object:
    """A setting's value as typed: JSON where it is JSON, and otherwise the text itself."""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def main() -> None:
    """Write the three files."""
    folder, host, *changes = sys.argv[1:]
    settings = SETTINGS | {"sdrs": sdrs(host)}
    for change in changes:
        key, _, text = change.partition("=")
        settings[key] = value(text)
    for name, content in (("settings", settings), ("bookmarks", BOOKMARKS), ("users", [])):
        (Path(folder) / f"{name}.json").write_text(json.dumps(content, indent=1))


if __name__ == "__main__":
    main()
