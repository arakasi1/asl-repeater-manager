# What a real Web SDR sent

Captures from OpenWebRX+ 1.2.135 in Docker, fed made-up signals, so that the decoders and the made-up Web SDR are checked against the real thing and not only against our own encoder. `tools/openwebrx.sh capture PORT` wrote them, and writes them again ([how to run it](../../docs/development.md#a-real-web-sdr-to-try-things-on)). Image: `slechev/openwebrxplus-softmbe`, built 2026-12-30, `sha256:fa651a4818154816f3ff541fa4707551e5c0f226ab737f524ba2a3b1ade67077`.

Nothing in them is from a real receiver or this project's machines: the site, signals and callers are made up (`tools/openwebrx/bands.py`), and the processor and temperature figures are replaced. They hold data that OpenWebRX+ sent, and none of its code.

## A file

- `about`: what it is.
- `settings`: what all `config` messages before the capture add up to. `waterfall_colors` is left out; `opening.json` has it.
- `messages`, in order, each with `at`, seconds from the start of the capture:
  - `received`: a text message, parsed (the greeting isn't JSON, so it is a string);
  - `binary`: a whole binary message in base64, its type byte included: 1 is waterfall, 2 is audio. WFM sends its audio as 4, and broadcast FM and IQ theirs as 6, which the dashboard can't play; none are captured;
  - `sent`: what the viewer sent.
- `expected`: what it decodes to (below), or `settings_after`, what the settings add up to at the end, where a null means removed.

| File | What it shows |
| --- | --- |
| `opening` | Everything a viewer gets when it connects, in order |
| `waterfall-2m`, `waterfall-uhf` | Compressed lines: 2.4 MS/s and 1.024 MS/s, 4096 bins |
| `waterfall-2m-none` | Uncompressed lines of 1024 bins |
| `waterfall-two-lines` | Two lines in one message |
| `audio-fm`, `audio-fm-none` | The same FM signal, compressed and not |
| `audio-stop` | The squelch closed and opened again |
| `audio-dmr` | A whole DMR call, with its `metadata` messages |
| `band-change` | Somebody else changes the band |
| `radio-change` | The viewer moves itself to the other radio |
| `refused-full`, `refused-banned` | A whole refused connection, which the server then closes |
| `no-radio` | Both radios fail |

## What is expected

- `hundredths_of_a_db`: every line, decoded, as base64 of 16-bit little-endian numbers, the 10 padding values left out. Divide by 100.
- `first_bins_db`: the first 8 bins of each uncompressed line.
- `carriers`: each steady carrier's frequency and bin. In a compressed line its peak can be one bin later, and is up to about 20 dB too low: the compression can't follow so narrow a signal.
- `fm_signals`: frequencies with an FM signal on them. They are about 8 kHz wide.
- `empty_channel`: a channel with nobody on it, and the mean of ten seconds of `smeter` there, in dB, with FM's filter.
- `rate`, `samples`, `tone_hz`: what the audio decodes to, and the tone in it. It starts in the middle of a block, and what comes before the first `SYNC` can't be decoded, so it isn't counted. DMR's tone is the voice coder's own test tone.
- `pcm`: every sample, as base64 of 16-bit little-endian numbers.

The compressed data was decoded by the `audioop` module of Python 3.11, not by our own code.

## From the waterfall's level to the squelch's

Take the mean **power** of the bins (not the mean of their dB), turn it back into dB, and then:

```text
squelch level = level + 70 - 10 log10(fft_size x 0.3974) + 10 log10(filter width / samp_rate)
```

70 is what the server takes off, 0.3974 the mean square of its Hamming window. On an empty channel this was within 0.3 dB of `smeter` in 45 setups: three sample rates, five FFT sizes, with and without compression, and filters of 2.6, 8 and 12.5 kHz.
