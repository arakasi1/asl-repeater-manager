# What an OpenWebRX client must do for waterfall and audio

Research for #380, part of the map in #379. Date: 2026-12-31.

Each claim carries a mark:

- **[S]** read in source, with the file and function. Unless another repo is named, that is the OpenWebRX+ 1.2.135 source.
- **[D]** documented, with a link.
- **[I]** inferred from the source or calculated. Nobody has watched it happen.

No live receiver was contacted, so nothing here is measured on the wire. "Still untested" at the end lists what that leaves open. OpenWebRX is AGPL, so this describes behavior in our own words and copies no code.

## Short answer

- One WebSocket at `ws/` carries everything. The client sends one text line, `SERVER DE CLIENT client=<name> type=receiver`, and the server starts sending JSON settings and binary waterfall lines. No login, cookie or token is needed.
- **The waterfall starts by itself and can't be turned off.** Audio starts only after `dspcontrol` with `action: start`. So a waterfall without audio is easy; audio without a waterfall doesn't exist, and a listener's connection always carries both.
- **The waterfall is the same bytes for every client of one radio.** One upstream connection can feed any number of viewers.
- **One connection hears one frequency.** Each extra frequency is another connection, another place on the receiver and another copy of the waterfall.
- At the defaults (4096 bins, 9 lines a second, ADPCM) a viewer costs about **148 kbit/s**; at 10 lines a second, about **165 kbit/s**. FM audio adds about **50 kbit/s** while the squelch is open and almost nothing while it is closed.
- Every connection takes one of the receiver's places (20 by default), whether or not it plays audio.
- There is no `Origin` check, so a browser may connect straight from another site's page.
- OpenWebRX+ bans an address for 12 hours when it opens about five connections at nearly the same moment. A lone client that reconnects slowly isn't at risk.
- Never send `selectprofile` or `setfrequency`: they change the band for everyone.
- OpenWebRX 1.2.2 and OpenWebRX+ speak the same protocol for all of this. OpenWebRX+ adds the bans, the per-address limit, locked profiles and stereo audio.

## Connecting

### Handshake

1. Open a WebSocket to the receiver's base address plus `ws/`. The slash at the end matters. [S: `owrx/http.py`, `Router`; `htdocs/openwebrx.js`, `open_websocket`]
2. Send the text line `SERVER DE CLIENT client=<name> type=receiver`. Only `type` is acted on (`receiver` or `map`). The server ignores anything else, silently, until it gets a valid line. [S: `owrx/connection.py`, `HandshakeMessageHandler`]
3. The server answers with the text line `CLIENT DE SERVER server=openwebrx version=v<version>`. OpenWebRX+ also says `server=openwebrx`, so the version is the only hint about the fork. [S: same]
4. Every later text message is JSON with a `type`. Most carry their content in `value`; `backoff` uses `reason`. [S: `owrx/connection.py`, the `write_*` methods]

The client may send its settings straight after the handshake line without waiting. The server reads messages one at a time, so they are handled once setup is done, and the stock page does this. [S: `owrx/websocket.py`, `read_loop`; `openwebrx.js`, `on_ws_opened`]

The WebSocket server is hand-written and small [S: `owrx/websocket.py`]:

- It negotiates no extensions, so there is no `permessage-deflate`.
- It sends a ping after 30 s without hearing from the client, but doesn't drop a client that never answers.
- It can't read client frames of 64 KiB or more, or fragmented ones. Ours are tiny.

### What arrives, in order

With the radio already running [S: `owrx/connection.py`, `OpenWebRxClient.__init__`, `OpenWebRxReceiverClient.__init__`, `setSdr`, `handleSdrAvailable`]:

1. `receiver_details`: name, location, `session_timeout` and so on.
2. `config` with site-wide settings: `fft_size`, `fft_compression`, `audio_compression`, `max_clients`, `waterfall_colors` and others.
3. `config` with what is known before a radio is picked, such as default `waterfall_levels`.
4. `secondary_config`, for digital modes only. Ignore it.
5. `config` with the band: `sdr_id`, `profile_id`, `center_freq`, `samp_rate`, `start_freq`, `start_offset_freq`, `start_mod`, `tuning_step`, `initial_squelch_level`, `waterfall_levels`.
6. `bookmarks`, `dial_frequencies` and, on OpenWebRX+, `bands`.
7. Waterfall lines, from here on.
8. `features`, `modes`, `profiles`.

`clients`, `cpuusage`, `temperature` and `battery` come from another thread and can appear anywhere. If the radio is still starting, 5 to 7 come after 8. A client should keep the latest value of each setting and not depend on the order, except that the settings a waterfall line needs always come before the first line. [I]

## Binary messages

The first byte is the type, and the rest is data. [S: `owrx/connection.py`; `openwebrx.js`, `on_ws_recv`]

| Type | Data | Needed here |
|---|---|---|
| 1 | Waterfall line | Yes |
| 2 | Audio, mono, at `output_rate` | Yes: FM, AM, SSB and digital voice |
| 3 | Small waterfall for digital modes | No |
| 4 | HD audio, mono, at `hd_output_rate` | Only for `wfm` |
| 6 | HD audio, stereo, at `hd_output_rate` (OpenWebRX+ 1.2.129 and later) | Only for `bcfm`, `drm`, `dab`, `hdr`, `iq` |

## Waterfall

### Format

- **Size and rate:** `fft_size` bins per line, `fft_fps` lines a second. The defaults are 4096 and 9. The settings page allows 256 to 16384 bins. [S: `owrx/config/defaults.py`; `owrx/controllers/settings/general.py`] The client is told `fft_size` but not `fft_fps`. [S: `global_config_keys`]
- **Compression:** `fft_compression` is `adpcm` (default) or `none`. It is the receiver's setting; a client can't choose. [S: `owrx/fft.py`, `SpectrumThread`]
- **`none`:** `fft_size` 32-bit floats, already in dB. They are in the server's byte order, which is little-endian on any normal host. [S: `csdr/chain/fft.py`; byte order I]
- **`adpcm`:** standard IMA ADPCM, 4 bits a value, low half of the byte first. [S: csdr [`adpcm.cpp`][csdr-adpcm], `FftAdpcmEncoder`]
  - Each line stands alone: reset the decoder (predictor 0, step index 0) before each one.
  - Each line starts with 10 padding values that repeat the first bin, to let the decoder settle. Throw them away.
  - Divide each value by 100 to get dB.
  - A line is therefore `(fft_size + 10) / 2` bytes: 2053 for 4096 bins.
- **Batches:** the server sends whatever its buffer holds, so a busy server could put two lines in one message. Split the data by the line length above instead of assuming one line. [I from pycsdr [`bufferreader.cpp`][pycsdr-reader]]

### Frequencies

Bins run from low to high, with the center frequency in the middle. [S: `csdr/chain/fft.py`, `FftSwap`; csdr `fftexchangesides.cpp`]

- Width of a bin: `samp_rate / fft_size`. At 2.048 MS/s and 4096 bins that is 500 Hz; at 2.4 MS/s, 586 Hz.
- Frequency of bin `i`: `center_freq - samp_rate / 2 + i * samp_rate / fft_size`.

A 12.5 kHz FM channel is about 25 bins wide at 500 Hz a bin. A drawer 1000 pixels wide shows about 4 bins in a pixel, so take the highest of them, or a narrow signal can disappear. [I]

### Levels

The numbers are relative dB, not dBm. Each is the average power of several FFTs, less a fixed 70 dB, and it depends on gain and `fft_size`. [S: `csdr/chain/fft.py`, `FftAverager`; csdr `logaveragepower.cpp`] The receiver suggests a color range in `waterfall_levels` (default -88 to -20) and may change it per profile. [S: `defaults.py`, `sdr_config_keys`]

ADPCM blurs sharp edges. In a simulation with our own codec and made-up data, a 45 dB step took about 5 bins to reach full height, a carrier 3 bins wide showed about 19 dB low, and the median error on noise was 0.1 dB. The first few bins were off by up to about 3 dB. It is good enough to see activity, not to measure signals. [I]

### Same for everyone

One thread per radio makes the lines and hands the same bytes to every client. [S: `owrx/source/__init__.py`, `writeSpectrumData`] Zoom, colors and levels are all done in the browser. [S: `htdocs/lib/Waterfall.js`] Two radios give two different waterfalls.

## Audio

### Starting it

Send these as JSON text messages. [S: `owrx/connection.py`, `handleTextMessage`; `htdocs/lib/Demodulator.js`, `start` and `set`]

1. `connectionproperties` with `params`: `output_rate` and `hd_output_rate`. Without it the server uses 12000 and 48000. [S: `owrx/dsp.py`, `DspManager`]
2. `dspcontrol` with `params`: `offset_freq`, `mod`, `low_cut`, `high_cut`, `squelch_level`, and `secondary_mod: false`.
3. `dspcontrol` with `action: start`.

If the client only sends `start`, it hears the profile's own start frequency and mode. [S: `DspManager.__init__`] There is no stop: closing the connection is the clean way to end audio. [S: `handleTextMessage`]

### Format

- **Rate:** the stock page divides the sound card's rate by a whole number to land between 8000 and 12000 Hz, and between 36000 and 48000 Hz for HD. A 48000 Hz card gives 12000 and 48000; a 44100 Hz card gives 11025 and 44100. The page then scales it back up. [S: `htdocs/lib/AudioEngine.js`, `setupResampling`, `findRate`] The server only checks that the value is an integer. [S: `dsp.py`, `validators`]
- **Compression:** `audio_compression` is `adpcm` (default) or `none`, the receiver's setting. `none` is signed 16-bit PCM.
- **ADPCM with sync** [S: csdr `adpcm.cpp`, `AdpcmEncoder`, `StereoAdpcmEncoder`; `AudioEngine.js`, `decodeWithSync`]:
  - The stream runs on across messages, and a block can be split between two of them. Keep the decoder's state.
  - Each block is the four letters `SYNC`, the step index and the predictor (16-bit integers each), then 1001 bytes of audio, which are 2002 samples.
  - Stereo has both channels' index and predictor (8 bytes), then 1001 pairs of bytes, left then right.
  - A decoder that joins late skips to the next `SYNC`, at most 167 ms away at 12000 Hz. A relay can therefore add a listener to a running stream without re-encoding. [I]

### Tuning, mode and filter

All of these are `dspcontrol` parameters, can change at any time and affect only this client. [S: `owrx/dsp.py`, `DspManager`; `csdr/chain/selector.py`]

- **`offset_freq`:** Hz from `center_freq`, as an integer. The server doesn't check that it is inside the band; the stock page keeps it within half of `samp_rate`. [S: `Demodulator.js`]
- **`mod`:** `nfm`, `am`, `usb`, `lsb`, `wfm`, `dmr` and so on. The `modes` message lists what the receiver offers, each with its default filter and whether the squelch works. FM's default filter is -4000 to 4000 Hz. [S: `owrx/modes.py`; `write_modes`]
- **`low_cut`, `high_cut`:** the filter's edges in Hz from the tuned frequency. Sending only `mod` leaves the old filter in place, so send all three together. [S: `dsp.py`, `setDemodulator`]
- **`squelch_level`:** in dB, compared with the power inside the filter. -150 means open. The server doesn't apply the profile's `initial_squelch_level`; the client has to send it. [S: `csdr/chain/selector.py`; `initial_squelch_level` is only passed on]

Once audio is started, `smeter` arrives four times a second. Its value is linear power: `10 * log10(value)` is the number to compare with the squelch. It isn't on the same scale as the waterfall. The stock auto-squelch adds `squelch_auto_margin` (default 10 dB) to it. [S: `selector.py`; `openwebrx.js`, `getLogSmeterValue`; `DemodulatorPanel.js`]

**A closed squelch sends no audio at all**, after a short tail (about 0.4 s). The player must treat a gap as silence, not as a fault. `smeter` keeps coming. [S: csdr `power.cpp`, `Squelch`; `selector.py`]

Digital voice modes ignore the squelch and need extra software on the receiver. [S: `modes.py`]

### One frequency for each connection

A connection has one demodulator with one offset. [S: `getDsp`, `DspManager`] The one way around it is OpenWebRX+'s `iq` mode (1.2.129 and later), which streams 48 kHz of raw signal for the client to demodulate itself, at about 386 kbit/s. It covers only repeaters within 48 kHz of each other, so it isn't useful here. [S: `csdr/chain/analog.py`, `IqStream`; use I]

## Which band is shown

- `config` has `sdr_id`, `profile_id`, `center_freq` and `samp_rate`. `profiles` lists each profile's `id`, as `<sdr_id>|<profile_id>`, and its name. Joining the two gives the band's name. [S: `setupStack`, `_sendProfiles`]
- When somebody changes the band, every client of that radio gets a new `config` with **only what changed**, and `null` for a setting that went away. Merge it into what you have. Changes may be spread over several messages. [S: `sendConfig`; several messages I]
- **Tune again after every change** to `center_freq`, `samp_rate` or `profile_id`: the server keeps the old offset, which is now a different frequency. The stock page waits 50 ms, then sends everything again, `start` included. [S: `DspManager`; `DemodulatorPanel.js`, `setCenterFrequency`]
- An admin's center frequency change moves the band without a new `profile_id`, so the shown range must come from `center_freq` and `samp_rate`, not the name. [S: `SdrSource.setCenterFreq`]
- `status.json` lists the profiles with their center and sample rate, but not which one is active. [S: `owrx/controllers/status.py`]

### Messages that affect other people

| Message | Effect |
|---|---|
| `selectprofile` | Changes the band **for everyone** on that radio, unless the profile is locked. Quick repeats lead to a ban. |
| `setfrequency` | Moves the center **for everyone**. Off by default. |
| `setsdr` | Moves **only this client** to another radio, on whatever band that radio shows. No ban score. |

[S: `handleTextMessage`, `setProfile`, `setSdr`; `SdrSource.activateProfile`]

`setsdr` matters if a site gets a second radio: with 2 m and 70 cm each locked on its own radio, a client picks the band with `setsdr` and changes nothing for anyone. A new client starts on the first radio that isn't locked. [S: `owrx/sdr.py`, `getFirstSource`]

OpenWebRX+ can lock a device (1.2.19) or a profile (1.2.103) with a "magic key". A locked change gets a `log_message` and nothing moves. [S: `setProfile`; D: [OpenWebRX+ changelog][plus-changelog]]

## When it doesn't work

| Situation | What the client sees |
|---|---|
| Receiver full | Handshake reply, `receiver_details`, `backoff` with "Too many clients", then close. |
| Too many from one address (`max_clients_per_ip`, default 20) | The same message as full. |
| Address banned | The same, with "Client address banned". |
| Ban lands while connected | The connection closes with no reason; the next try says banned. |
| Browser name or network banned by the owner | HTTP 404 instead of the upgrade, on every path. |
| No radio available | `sdr_error`; the connection **stays open** and recovers when a radio comes back. |
| Radio failed or switched off | `log_message`, then a move to another radio, or `sdr_error`. |
| Radio slow to start | Connected, but no waterfall. The server tries 10 times, 15 s apart. |
| Receiver stopped or unreachable | Closed or refused connection. |
| Client too slow | Closed once 100 messages are waiting (about 11 s of waterfall), or when a write stalls for 10 s. |

[S: `OpenWebRxReceiverClient.__init__`; `owrx/client.py`; `owrx/http.py`, `route`; `owrx/source/__init__.py`, `start`; `Client.mp_send`; `websocket.py`, `_sendBytes`]

**An open connection can go silent**, so a client needs a timer that notices when waterfall lines stop:

- In the 1.2.135 source read here, a listener leaving at the wrong moment can end the thread that feeds the waterfall to everyone. That was [fixed on 2026-12-28][fix-160], under the same version number. [D; the effect I]
- From about 1.2.91 to 1.2.134, a client that tripped the connect check got an error inside the server instead of a ban: the handshake reply, then nothing. It was [fixed on 2026-12-26][fix-154]. [D; the effect I]

`/metrics.json` gives the current number of clients (`openwebrx.users`) and `/status.json` gives the limit, both without a login and without taking a place. [S: `owrx/metrics.py`, `controllers/metrics.py`, `status.py`] The stock `robots.txt` allows both but asks robots for no more than one visit an hour, and disallows everything else. [S: `htdocs/robots.txt`]

### The robot ban (OpenWebRX+ only)

On by default (`bot_ban_enabled`). A ban lasts 12 hours, covers the whole address, closes all of its connections, and is held in memory, so a restart of the receiver clears it. [S: `client.py`, `banIp`; `connection.py`]

**On connecting:** for each connection the address *still has open*, the score is 10 minus its age in seconds, and never below 0. At 30 or more, the address is banned. [S: `ClientRegistry.robotScore`] By that arithmetic [I]:

- Three open connections can't reach 30 in practice. The fifth connection in a burst does.
- Opening one every 1.5 s or slower never does (28.5 at most). One every 1.4 s does (30.8).
- Closed connections don't count. A single client that reconnects is safe once the server has noticed that the old connection closed. After a network cut, that can take a while.

**On changing profile:** each change adds 10 minus the seconds since the last one (or since connecting), and 30 is a ban. A client that never sends `selectprofile` can't trigger it. [S: `setProfile`]

The stock page waits 1 s before its first reconnect, 32 s after a `backoff`, and doubles each time up to about 8.5 minutes. [S: `openwebrx.js`, `on_ws_closed`] We should be no quicker, with some randomness added.

**Whose address counts:** the direct peer's, unless that is a private address or a listed trusted proxy; then it is the first one in `X-Forwarded-For`. [S: `ClientRegistry.getIp`] So a receiver behind a tunnel or proxy still tells visitors apart if the proxy sends that header.

Owners can also ban by browser name. The settings page suggests it for robots and for other apps that hold many connections open. [S: `controllers/settings/general.py`] A server-side client should send an honest name and get the owner's OK.

## Browser rules

- **Origin:** never read, so any site's page can connect. [S: `websocket.py`, `controllers/websocket.py`; no mention of `Origin` in the server]
- **CORS:** doesn't apply to WebSockets. It does apply to `status.json` and `metrics.json`, which send no CORS header, so a page on another site can't read them. [S: `controllers/__init__.py`, `send_response`; effect I]
- **HTTPS:** a dashboard served over HTTPS can only open `wss://`, so the receiver needs HTTPS too. OpenWebRX+ has built-in certificates since 1.2.135; otherwise it takes a proxy. [I; D: [changelog][plus-changelog]]
- **Our own page:** its Content Security Policy has `connect-src 'self'`, so going direct means adding the receiver's address there. [S: this repo, `asl_rm/server.py`, `SECURITY_HEADERS`]
- **Autoplay:** browsers hold back sound until a click, which fits "audio starts only on a click". [S: the stock page shows an overlay for it, `openwebrx_init`]

A link for phones can carry the tuning after the hash: `#freq=<Hz>,mod=<mode>,sql=<dB>`. It is ignored if the frequency isn't in the band shown. [S: `DemodulatorPanel.js`, `parseHash`, `validateHash`]

## Bandwidth

Calculated, not measured. [I] The figures count WebSocket bytes. TCP/IP headers add about 8% to the waterfall (the server writes in pieces of 1024 bytes: 3 packets of 52 bytes of headers per line) and about 7 kbit/s to audio, plus a little for TLS.

### Waterfall, for each viewer

Bytes per line = data + 1 type byte + 4 bytes of WebSocket header.

| Setting | Bytes per line | Per second | kbit/s | GB a day |
|---|---|---|---|---|
| 4096 bins, 9 a second, ADPCM (default) | (4096 + 10) / 2 + 5 = 2058 | × 9 = 18,522 | **148** | 1.6 |
| 4096 bins, 10 a second, ADPCM | 2058 | × 10 = 20,580 | **165** | 1.8 |
| 4096 bins, 9 a second, `none` | 4096 × 4 + 5 = 16,389 | × 9 = 147,501 | 1180 | 12.7 |
| 4096 bins, 10 a second, `none` | 16,389 | × 10 = 163,890 | 1311 | 14.2 |

The sample rate doesn't change this.

### Audio, for each listener

ADPCM is half a byte a sample, and the sync adds 0.8%: 12,000 / 2 × 1009 / 1001 = 6,048 bytes a second.

| Kind | ADPCM kbit/s | `none` kbit/s |
|---|---|---|
| FM and other normal modes, 12000 Hz | **48** | 192 |
| HD mono, 48000 Hz | 194 | 768 |
| HD stereo, 48000 Hz | 386 | 1536 |

`smeter` adds about 2 kbit/s. While the squelch is closed, that is all there is.

### Relay or direct

With the defaults, for `V` viewers, of whom `L` listen to `F` different frequencies:

| | Direct | Relayed by the dashboard |
|---|---|---|
| Places used on the receiver | V | 1 + F (or F, if a listening connection also supplies the waterfall) |
| Receiver's upload, kbit/s | 148 V + 50 L | 148 + 198 F |
| Dashboard's upload, kbit/s | 0 | 148 V + 50 L |
| 20 viewers, 5 listeners on 2 frequencies | 20 places (the default limit), 3.2 Mbit/s from the receiver | 3 places, 0.5 Mbit/s from the receiver, 3.2 Mbit/s from the dashboard |

What each choice brings with it [I]:

- **Direct:** each viewer has their own address, so a ban hits one person. But the dashboard can't enforce its cap on listeners, each open drawer takes a place, the receiver sees visitors' addresses, and the receiver needs `wss://`.
- **Relay:** a cap can be enforced and access can follow the dashboard's rules. But all upstream connections share one address, so a ban cuts off everyone for 12 hours, and `max_clients_per_ip` limits the number of frequencies. It must open connections one at a time, at least 2 s apart, also after a restart.
- A relay can pass waterfall lines and ADPCM audio on unchanged. The dashboard needn't decode anything.
- **A relay that stays connected with nobody watching** keeps the radio running, and stops the owner's own profile schedule, which waits until no user is connected. [S: `owrx/service/schedule.py`, `selectProfile`; `SdrSource.checkStatus`] Disconnect soon after the last viewer leaves. A direct viewer who leaves the drawer open has the same effect.

## Forks and versions

| | OpenWebRX 1.2.2 and development branch | OpenWebRX+ |
|---|---|---|
| Handshake, JSON types used here, binary types 1 to 4 | Same | Same |
| Waterfall and mono audio ADPCM, -70 dB offset, defaults 4096 / 9 / 20 clients | Same | Same |
| Stereo audio (type 6) | No | 1.2.129 |
| Per-address limit | No | 1.2.87 |
| Admin bans | No | 1.2.39 |
| Robot ban | No | 1.2.89; can be turned off since 1.2.91 |
| Trusted proxies | No | 1.2.109 |
| Banned browser names and networks | No | 1.2.133 |
| Locked devices / profiles | No | 1.2.19 / 1.2.103 |
| `bands`, `temperature`, `battery`, `chat_message` | No | Yes |
| Squelch | Closes at once | Holds about 0.1 s first |

[S: a comparison of both repos' `connection.py`, `client.py`, `websocket.py`, `fft.py`, `dsp.py`, and csdr's `adpcm.cpp` and `power.cpp`, at the commits below; versions D: [OpenWebRX+ changelog][plus-changelog]]

Older OpenWebRX [S: its tags; D: [changelog][orig-changelog]]:

- HD audio (type 4) came in 0.20.0. Types 1 to 3 are in 0.18.0.
- The `SYNC` blocks in audio came with 1.2.0, so an older receiver's ADPCM audio needs a different decoder. **Support 1.2.0 and later.**

The protocol has no version number and no promise of stability. Ignore unknown JSON types, binary types and settings, and check the length of waterfall lines.

## Still untested

Nothing was tried against a running receiver. These need one, with its owner's OK:

1. The real bandwidth, and whether lines ever arrive two to a message.
2. Whether a proxy or tunnel in front of a receiver passes the WebSocket and `X-Forwarded-For` as expected.
3. How soon the server notices a dropped connection, which decides how safe a quick reconnect is.
4. Whether audio comes back after a band change. Most radios (RTL-SDR included) change band without restarting. A few types restart, and from the source it isn't clear that a listener gets audio again without reconnecting.
5. Whether joining an ADPCM audio stream in the middle sounds clean.
6. How the ADPCM blur looks on real narrow signals.
7. What a second radio does in practice with `setsdr`.
8. The load on the receiver's processor for each listener.

## Sources

- OpenWebRX+ 1.2.135 source, server and page, from an installed copy. It is slightly older than the tip of the repo below, which has the same version number.
- [luarvique/openwebrx][plus-repo] at `4d551870`, [luarvique/csdr][plus-csdr] at `2684a5cc`, [luarvique/pycsdr][plus-pycsdr] at `8a0b78c6`.
- [jketterl/openwebrx][orig-repo] at `640c5b0b` and its tags 0.18.0 to 1.2.2, [jketterl/csdr][orig-csdr] at `1f15b8c5`.

[plus-repo]: https://github.com/luarvique/openwebrx/tree/4d551870725820e6238d51a4c313ea15669d1e99
[plus-csdr]: https://github.com/luarvique/csdr/tree/2684a5cc3301edb17d5f0f38fc0be52653494167
[plus-pycsdr]: https://github.com/luarvique/pycsdr/tree/8a0b78c67309bbeb9319ea2dc3f7726df052be78
[orig-repo]: https://github.com/jketterl/openwebrx/tree/640c5b0b3e19b10d823a7ee703f2a683ec848eac
[orig-csdr]: https://github.com/jketterl/csdr/tree/1f15b8c5177cb348602da19e82bf0d62426ab8eb
[plus-changelog]: https://github.com/luarvique/openwebrx/blob/4d551870725820e6238d51a4c313ea15669d1e99/CHANGELOG.md
[orig-changelog]: https://github.com/jketterl/openwebrx/blob/640c5b0b3e19b10d823a7ee703f2a683ec848eac/CHANGELOG.md
[csdr-adpcm]: https://github.com/luarvique/csdr/blob/2684a5cc3301edb17d5f0f38fc0be52653494167/src/lib/adpcm.cpp
[pycsdr-reader]: https://github.com/luarvique/pycsdr/blob/8a0b78c67309bbeb9319ea2dc3f7726df052be78/src/bufferreader.cpp
[fix-154]: https://github.com/luarvique/openwebrx/commit/c9f68a7a0f3b03140571b71e341c8d627c6a258b
[fix-160]: https://github.com/luarvique/openwebrx/commit/fb7bad470fa51a7c0204f0a2ae26291a392e2fa4
