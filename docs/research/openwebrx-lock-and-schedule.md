# How OpenWebRX's band lock, schedule and open connections interact

Research for #381, part of the map in #379. It feeds #383 (when the dashboard lets go of the Web SDR) and #385 (one Web SDR or several).

Everything here comes from reading. No receiver was connected to or tested.

## Short answer

- **Any receiver connection to a radio stops that radio's return to its scheduled band.** The band doesn't matter, and neither does audio: a connection that only shows the waterfall counts the same as one that is listening. A connection to a different radio on the same Web SDR doesn't count.
- **The return starts 10 seconds after the last receiver connection to that radio ends.** If anyone connects within those 10 seconds, the return is skipped, and the next wait starts only when the radio is empty again. Without a schedule, nothing ever brings the radio back.
- **An open connection holds up the whole schedule**, not just the return after an admin's change. A scheduled change of band at a set hour doesn't happen while anyone is connected.
- **The lock (`key_locked`) stops one thing: choosing a profile without the key.** The scheduler ignores it. An empty `magic_key` turns the lock off. The default key is published in the source, so the owner must set their own.
- **Being logged in as admin doesn't get past the lock.** An admin gives the key in the page's address, like anyone else.
- **`allow_center_freq_changes` is a second way to move the radio.** It needs the key, but it ignores `key_locked`. A radio moved this way may *not* come back by itself (see [A shifted center frequency can stay](#a-shifted-center-frequency-can-stay)).
- **A client can't reliably tell that it is the last one on a radio.** The `clients` message counts receiver connections on the whole Web SDR. A count of 1 does mean "only me"; a higher count doesn't say which radio the others are on.
- **Lock, schedule and "in use" are per radio.** The user count, the user limit and the key are per Web SDR.

## Sources and marks

- **[S]** read in the OpenWebRX+ 1.2.135 source, with the file and function. Paths are under `owrx/` unless they start with `htdocs/`.
- **[D]** documented, with a link.
- **[I]** inferred from the source, by following more than one piece of it or by reasoning about timing. Not seen happening.

The source that was read is a copy from an installed 1.2.135. The files cited from it were compared with [upstream commit `4d55187`](https://github.com/luarvique/openwebrx/tree/4d551870725820e6238d51a4c313ea15669d1e99) and are the same, except `websocket.py`, where a later fix makes closing a connection safer; the parts cited here are the same.

A *radio* here is what OpenWebRX calls an SDR device or source. A *profile* is one band setup of a radio: center frequency, sample rate, starting frequency and mode.

## The lock

### `key_locked` and `magic_key`

- `key_locked` can be set on a radio and on a profile. The settings page labels it "Require magic key to switch profile". On a radio it covers every switch; on a profile, switches to it and away from it. [S: `source/__init__.py`, `SdrDeviceDescription.getInputs`, `SdrSource.isLocked`]
- The check runs on `selectprofile` only. It asks whether the wanted profile is locked, then whether the current profile or the radio is. If so, the message must carry the right key. [S: `connection.py`, `setProfile`, `_allowed`; `source/__init__.py`, `isLocked`]
- `magic_key` is one key for the whole Web SDR. [S: `config/defaults.py`; `controllers/settings/general.py`]
- **An empty `magic_key` lets everyone through**, so `key_locked` then does nothing. [S: `connection.py`, `_allowed`] The settings page says the same: leave it empty to leave these features unprotected. [S: `controllers/settings/general.py`]
- **The default isn't empty.** It is a fixed word in the public source, so on a Web SDR where nobody changed it, the lock stops only people who haven't looked it up. [S: `config/defaults.py`]
- **A profile's own setting wins over the radio's while that profile is in use.** If the option was added to a profile and left unticked, the stored "no" hides the radio's "yes", and anyone can switch from that profile to any profile that isn't locked itself. To lock a whole radio, tick it on the radio and don't add it to the profiles. [I, from `SdrSource.isLocked`, the layer order in `SdrSource.__init__`, and `CheckboxInput.parse` in `form/input/__init__.py`]
- A client isn't told that a radio or a profile is locked. Neither the `config` nor the `profiles` message says so. [S: `connection.py`, `sdr_config_keys`, `global_config_keys`, `_sendProfiles`]

### What else can move the radio

| Message | What it does | Does `key_locked` cover it? | Does it need the key? |
| --- | --- | --- | --- |
| `selectprofile` | Moves the client to the named radio, then changes that radio's profile for everyone on it | Yes, the profile change. Not the move to the other radio | Only when locked |
| `setfrequency` | Shifts the radio's center frequency for everyone on it | **No** | Always, unless `magic_key` is empty. Works only with `allow_center_freq_changes` on (off by default) |
| `setsdr` | Moves this client to another radio, on whatever band that radio is on. Changes no radio's band | No | No |
| `dspcontrol` | Tunes this client inside the band. Changes nothing for others | No | No |
| `connectionproperties`, `sendmessage` | Nothing to do with the band | No | No |
| `txcontrol` | Keys a connected transceiver, if one is set up | No | Yes, unless `magic_key` is empty |

[S: `connection.py`, `handleTextMessage`, `setProfile`, `setSdr`; `config/defaults.py`; `dsp.py`, `DspManager.__init__` for what a client may set]

So for a full lock the owner sets `key_locked` on the radio, sets their own `magic_key`, and leaves `allow_center_freq_changes` off (or accepts that key holders can shift the center).

Outside these messages, an admin can move the radio from the settings pages: by editing the schedule, or the center frequency of the profile in use. The settings pages have no "switch to this profile" button. [I, from every caller of `activateProfile` and `setCenterFreq`]

### What a refused visitor sees

1. A `log_message` saying that the profile is locked and the current one stays. The web page shows it in red in its log panel, which it opens. [S: `connection.py`, `setProfile`; `htdocs/openwebrx.js`, `on_ws_recv`, `divlog`]
2. The server then detaches the client from the radio and attaches it again, so that the page's band list jumps back. The client gets `config` messages again: first one that empties the radio's values (many are `null`), then one with the current values. [S: `connection.py`, `resetSdr`; I for the order, from `setupStack` and `PropertyStack` in `property/__init__.py`]
3. The connection stays open, and refusals don't count toward the ban on suspected robots. [S: `connection.py`, `setProfile`]

Two side effects:

- **Asking for a locked profile on another radio still moves the client to that radio.** The move comes before the lock check, so the message about "keeping" the profile then refers to the new radio's band. [S: `connection.py`, `setProfile`]
- If the refused visitor was the only user of a radio with no scheduled entry in force and "always on" not set, the short detach stops the radio and starts it again. [I, from `resetSdr`, `SdrSource.removeClient`, `checkStatus`]

### How an admin gives the key

- In the address of the receiver page, after the hash: `#key=…`. The page then sends it with every `selectprofile` and `setfrequency`. [S: `htdocs/lib/DemodulatorPanel.js`, `transformHashParams`, `startDemodulator`; `htdocs/openwebrx.js`, `sdr_profile_changed`, `jumpBySteps`] [D: [OpenWebRX+ guide](https://fms.komkon.org/OWRX/), "Magic Key"]
- The page keeps the key in the address as it updates it, so **copying the address shares the key**. [S: `htdocs/lib/DemodulatorPanel.js`, `updateHash`]
- An optional plugin named `key` adds a field for it to the page's settings and remembers it in the browser. The owner has to turn the plugin on. [S: `htdocs/lib/Plugins.js`, `KeyPlugin`; `htdocs/plugins.js`] [D: [changelog](https://github.com/luarvique/openwebrx/blob/4d551870725820e6238d51a4c313ea15669d1e99/CHANGELOG.md), 1.2.125]
- **Being logged in makes no difference.** The WebSocket never looks at the login; only the key counts. A login opens the settings, where an admin can read or change the key. [S: `controllers/websocket.py`; `connection.py`, `_allowed`]

## The schedule

### Who ignores the lock

- **The scheduler ignores it.** It switches the profile directly, without the check. [S: `service/schedule.py`, `_setCurrentEntry`; `source/__init__.py`, `activateProfile`] The guide recommends the lock for exactly this case, a radio that follows its own schedule. [D: [OpenWebRX+ guide](https://fms.komkon.org/OWRX/), the question about keeping users from changing profiles]
- **Background decoders never change the band**, so the lock doesn't concern them. They follow it: when the center frequency or sample rate changes, they stop, and about 10 seconds later the ones that fit the new band start. [S: `service/__init__.py`, `ServiceHandler.onFrequencyChange`, `_scheduleServiceStartup`, `updateServices`]
- **Decoders keep running while people listen**, on whatever band the radio is on. [S: `ServiceHandler`, which doesn't check for users] [D: [OpenWebRX wiki, Background decoding](https://github.com/jketterl/openwebrx/wiki/Background-decoding)] They are off by default (`services_enabled`). [S: `config/defaults.py`]
- Decoders don't count as users and don't keep the radio running. With no users, no scheduled entry and "always on" not set, the radio stops, and they stop with it. [S: `ServiceHandler.getClientClass`; `source/__init__.py`, `checkStatus`]

### What brings the radio back

1. The last user of the radio leaves, and the radio goes from busy to idle. [S: `source/__init__.py`, `removeClient`, `checkStatus`, `setBusyState`]
2. The scheduler starts a 10-second timer. If the radio also stops, the timer starts over at that point. [S: `service/schedule.py`, `onBusyStateChange`, `onStateChange`, `scheduleSelection`]
3. When it fires, the scheduler looks for users again. If there is one, it does nothing and **doesn't set another timer**. [S: `selectProfile`]
4. If there is none, it selects the profile scheduled for that moment and starts the radio if needed. [S: `selectProfile`, `_setCurrentEntry`]

What follows:

- **Time to return:** 10 seconds after the last connection ends, plus the time to retune, or to stop and start the radio. Decoders need about 10 seconds more. [I]
- **A break shorter than 10 seconds achieves nothing.** A client that drops and reconnects sooner cancels the return in effect, however often it does so. The same goes for a page reload. [I]
- **A client that vanishes without closing counts until the server notices.** The server pings after 30 seconds of silence but sets no deadline for the answer; it notices when a write fails or stays blocked for 10 seconds. A clean close avoids the wait. [S: `websocket.py`, `resetPing`, `sendPing`, `_sendBytes`; I for the effect]
- **No schedule, no return.** The radio keeps the last profile that anyone chose, even if it stops and starts. [S: `selectProfile`] [I for the restart]
- **Gaps in the schedule count as no schedule** until the next entry begins. An entry of `0000-0000` covers the whole day. Times are UTC. [S: `service/schedule.py`, `TimeScheduleEntry`, `selectProfile`]
- "Always on" (`always-on`) keeps the radio running with no users. It doesn't choose a band. [S: `source/__init__.py`, `checkStatus`]

### The working assumption, tested

The assumption was that any connected receiver client, on any band, stops the return to the scheduled band. **The source confirms it for clients on the same radio, and corrects it for the others.**

Three kinds of object count as a user of a radio [S: each one's `getClientClass`]:

- the receiver connection itself (`connection.py`, `OpenWebRxReceiverClient`), from the moment its handshake is accepted;
- its demodulator (`dsp.py`, `DspManager`), which is created for every connection once the radio runs, even one that never starts audio;
- the radio's waterfall thread (`fft.py`, `SpectrumThread`), which runs while at least one connection is attached.

All three go away when the connections do. [S: `connection.py`, `close`, `stopDsp`; `source/__init__.py`, `removeSpectrumClient`]

A connection needn't ask for anything to count, or to get the waterfall. Audio needs a `dspcontrol` message with the action `start`; the waterfall doesn't. [S: `connection.py`, `handleSdrAvailable`, `handleTextMessage`]

These **don't** stop the return:

- a receiver connection attached to another radio;
- a map connection (`type=map`), which attaches to no radio;
- a connection refused because the Web SDR is full or the address is banned;
- a plain web request, such as `/status.json` or `/metrics`;
- background decoders and the scheduler itself.

[S: `connection.py`, `MapConnection`, `OpenWebRxReceiverClient.__init__`; `service/`; `controllers/status.py`, `controllers/metrics.py`]

### A shifted center frequency can stay

`setfrequency` changes the center frequency on top of the profile and leaves the profile's name as it was. Choosing a profile sends out only the values that differ from the profile in use. So if the radio is shifted while it is *already on its scheduled profile*, the scheduler later selects the same profile, nothing differs, and **the shift stays**. Selecting a profile with a different center frequency clears it. [I, from `source/__init__.py`, `setCenterFreq`, `_handleCenterFreqChanged`, and `property/__init__.py`, `PropertyCarousel.switch`]

The changelog for 1.2.17 says that shifts surviving a profile change were fixed; by this reading the fix covers a change to a different profile. [D: [changelog](https://github.com/luarvique/openwebrx/blob/4d551870725820e6238d51a4c313ea15669d1e99/CHANGELOG.md)]

For a client: go by `center_freq` and `samp_rate` to say which band is shown, not by the profile alone.

## Can a client tell that it is the only one left?

- The `clients` message carries the number of receiver connections **on the whole Web SDR**, the client itself included. It is sent to everyone whenever a receiver client joins or leaves. [S: `client.py`, `ClientRegistry.broadcast`, `addClient`, `removeClient`; `connection.py`, `write_clients`]
- On a Web SDR with one radio, that is enough: 1 means "only me".
- With several radios, 1 still means "only me", but 2 or more doesn't say whether anyone else is on *this* radio. No message tells a client that. [S: the message types in `connection.py`]
- Map connections aren't counted. Other dashboards are, and can't be told from people. Two dashboards that each wait to be the last would wait forever. [I]
- The same total can be read **without a connection**, as `openwebrx.users` at `/metrics.json` and as `openwebrx_users` at `/metrics`. Neither asks for a login. [S: `metrics.py`; `controllers/metrics.py`; `http.py`]
- `/status.json` lists each radio's profiles but not the one in use, so it can't show whether the radio is back. [S: `controllers/status.py`] Users per radio and the current profile are on the settings pages, which need a login. [S: `controllers/settings/sdr.py`; `controllers/clients.py`]

## What a client receives when the band changes under it

- The connection stays open. A `config` message brings **only the values that changed**, plus `sdr_id` whenever `profile_id` changed. [S: `connection.py`, `setupStack`]
- **The change can come in two `config` messages.** The first has the new profile and sample rate, the second the new `center_freq`. In the first, `start_offset_freq` may be worked out from the *old* center. A client should merge the messages and wait a moment before it redraws or retunes; the web page waits 50 ms. [I, from the wiring order in `SdrSource.__init__`; S: `htdocs/lib/DemodulatorPanel.js`, `setCenterFrequency`]
- New `bands`, `dial_frequencies` and `bookmarks` messages follow. [S: `connection.py`, `setupStack`]
- The profile's name isn't in `config`. It has to be looked up in the `profiles` message under `sdr_id|profile_id`. The name there is the radio's name and the profile's name joined. [S: `source/__init__.py`, `SdrSource.__init__`; `sdr.py`, `getAvailableProfileNames`]
- Nothing says who or what changed the band. [S: the message types in `connection.py`]
- **A listener keeps their distance from the center.** The server holds the offset and mode that the client last sent, so after a change the client hears the same offset in the new band until it sends new ones. [I, from `dsp.py`, `DspManager.__init__`, `setProperty`]
- Radios driven through a "connector" retune while running. "Direct" ones stop and start, which interrupts the waterfall and audio. [S: `source/connector.py` and `source/direct.py`, `onPropertyChange`]

## Several radios on one Web SDR

- **First radio:** the first one in the configured order that isn't locked right now; if all are locked, the first one. A lock on the profile in use counts here too. **So locking or unlocking can change which radio a new client starts on.** [S: `sdr.py`, `getFirstSource`; `connection.py`, `OpenWebRxReceiverClient.__init__`]
- **Picking a radio:** send `setsdr` with the radio's id. It needs no key and changes no band. The ids are the part before the `|` in the `profiles` message. [S: `connection.py`, `handleTextMessage`, `setSdr`]
- Picking with `selectprofile` instead would change the band for everyone on an unlocked radio. Frequent ones can also get the address banned for 12 hours, on by default (`bot_ban_enabled`). `setsdr` has no such count. Several new connections from one address within a few seconds do count. [S: `connection.py`, `setProfile`, `OpenWebRxReceiverClient.__init__`; `client.py`, `robotScore`, `banClient`; `config/defaults.py`]
- **An id that doesn't exist gives the first radio**, without an error. [S: `connection.py`, `setSdr`]
- **A radio that fails or is turned off moves its clients to the first available one**, with a `log_message`. They aren't moved back later. So a client must check `sdr_id` in every `config`. If no radio is left, it gets `sdr_error`. [S: `connection.py`, `onFail`, `onDisable`, `onShutdown`, `setSdr`]
- **One connection shows one radio at a time.** Showing two at once takes two connections, and each counts toward the Web SDR's limits (`max_clients`, `max_clients_per_ip`, both 20 by default). [S: `connection.py`, `setSdr`; `client.py`, `addClient`; `config/defaults.py`]

| Per radio | Per Web SDR |
| --- | --- |
| `key_locked` (and per profile) | `magic_key` |
| The schedule and its timer | `allow_center_freq_changes` |
| Whether it is in use | The `clients` count and the limits |
| `always-on` | `services_enabled` and the list of decoders |

[S: `source/__init__.py`, `getInputs`, `getDeviceOptionalKeys`; `service/schedule.py`, `ServiceScheduler`; `client.py`; `config/defaults.py`] The wiki also says that each device has its own schedule. [D: [Background decoding](https://github.com/jketterl/openwebrx/wiki/Background-decoding)]

## OpenWebRX and OpenWebRX+

The original OpenWebRX, compared at [commit `640c5b0`](https://github.com/jketterl/openwebrx/tree/640c5b0b3e19b10d823a7ee703f2a683ec848eac):

- It has no `key_locked`, `magic_key` or `setfrequency`. **Anyone can change the band, and it can't be locked.** [S: its `owrx/connection.py`, `owrx/source/__init__.py`]
- Its scheduler is the same file, so the 10 seconds and the effect of an open connection are the same. [S: its `owrx/service/schedule.py`]
- A new client gets the first radio in the list. [S: its `owrx/sdr.py`, `getFirstSource`]

When OpenWebRX+ got these features [D: [changelog](https://github.com/luarvique/openwebrx/blob/4d551870725820e6238d51a4c313ea15669d1e99/CHANGELOG.md)]:

| Version | Change |
| --- | --- |
| 1.2.16 | Center frequency changes, and the key for them |
| 1.2.19 | The lock on a radio |
| 1.2.26 | A refused switch no longer resets every connection |
| 1.2.103 | The lock on a single profile |
| 1.2.125 | The sample plugin for entering the key |

## What this means for the next tickets

**For #383:**

- To let the radio return, the dashboard has to close its connection cleanly and stay away for well over 10 seconds. The return needs everyone else gone too, so leaving while others are connected achieves nothing by itself.
- Staying connected while the radio is on its usual band holds up nothing if one entry covers the whole day. If the schedule has several entries, it holds up the changes between them.
- While away, the dashboard can watch the total at `/metrics.json`, but it can't see the band without connecting, and connecting stops a return that hasn't happened yet.

**For #385:**

- A Web SDR with two radios needs a radio chosen by id, and a connection for each radio shown.
- The band, its edges and its name can be read from the Web SDR. Whether it is locked, and what its usual band is, can't.

## Not tested

- Everything marked [I], above all the shifted center frequency that stays, the order of the two `config` messages, and the unticked profile box that hides the radio's lock.
- The real time to return, on real hardware and through a proxy, and how soon the server notices a client that vanished.
- Whether audio needs a new `start` after a "direct" radio restarts under a listener.
- Whether a site's proxy lets `/metrics.json` through.
- Versions other than 1.2.135, beyond the changelog.
