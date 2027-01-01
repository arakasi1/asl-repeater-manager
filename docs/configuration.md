# Configuration

`asl-rm.ini`, with paths relative to the file's own folder:

| Section | Keys |
| --- | --- |
| `[server]` | `listen` (comma-separated), `port`, `public` (`read` lets anyone watch, `limited` lets anyone watch the network but not what's about running the site, and caps someone who isn't logged in at 10 live connections per client address (behind a trusted proxy, the client's own address, not the proxy's; an IPv6 client counts per /64; the next is refused with HTTP 429), `none` requires a login; anything else means `read`; see [Who sees what](users.md#who-sees-what)), `data_dir`, `demo`, `trusted_proxies` |
| `[site]` | `title`, `callsign`, `location`, `welcome`, `site_tag` (a short tag such as a club's initials, shown on your own hubs and repeaters like a partner's `operator` tag; [below](#node-roles-labels-and-operators)), `stylesheet` (the [site stylesheet](themes.md#site-stylesheet-and-fonts); default `custom.css` beside `asl-rm.ini`, so `/etc/asl-rm/custom.css`), `network_map` (`no`, `local` or `asl`; default `no`: the [network map](features.md#network-map); `asl` reads AllStarLink's stats for [far rings](features.md#network-map-far-rings), the network beyond your links, and [who is keyed beyond](features.md#network-map-who-is-keyed-beyond-the-outside-link) a node a hub dialed out to, an internet fetch), `site_tag_colors` (`TAG:#rrggbb, ...`: a color for each site or `operator` tag, on sites with node roles; [color with meaning](features.md#color-with-meaning-on-tags-and-rows)) |
| `[nodes]` | `file`: AMI logins in Allmon3 / supermon-ng stanza format (`host`, `port`, `user`, `pass` or `passwd`, `voters`, `multinodes`), plus `role`, `label`, `operator`, `control`, `key_events`, `rx_meter`, `frequency`, `tone`, `timeout`, `max_behind`, `behind_exempt`, `network`, `carries`, `bridged_to`, `talkers`, `club`, `callsign` and `message_template` ([below](#node-roles-labels-and-operators)) |
| `[favorites]` | `directory` holding Supermon-style `favorites.ini` files |
| `[commands]` | `file` with the command templates for the More commands menu |
| `[database]` | `url`, `file`, `private` (your own node names, see [Private node names](node-names.md)), `refresh_minutes` for the AllStar node directory; `private_below` (default 2000): the threshold for counting nodes behind an [open hub](features.md#open-hubs)'s visitors, which never counts node numbers below it (it changes nothing else: the rest of the dashboard always takes numbers below 2000 as private, except that in demo mode the [far rings](features.md#network-map-far-rings) take it as where public numbers start); `callsign_lookup` (default off; `callook` looks up [callsign names](#callsign-names) at callook.info); `tones` (default off; `asl` fills [tones from AllStarLink's directory](#tones-from-allstarlinks-directory)) |
| `[stats]` | `enabled`, `min_gap_seconds` between AllStar per-node stats request starts (default 2.2, floor 2.0, max 60, non-finite falls back to the default; ASL allows 30/minute/IP). Favorites are asked about only while some page shows them ([Favorites checked only while shown](features.md#favorites-checked-only-while-shown-general-fix)) |
| `[history]` | `enabled`, `keep_days` for last heard (default 90; older installs have `30` written in), `kerchunk_seconds` (default 1.5, see [Last heard](last-heard.md#kerchunks)), `timezone` for [daily totals](last-heard.md#daily-totals) (blank: the system's), `stats_page` (`auto`, `yes` or `no`; default `auto`, on with node roles) for the [Stats](stats.md) page, `nodestat_seconds` (default 5) for how often each repeater's [air time](last-heard.md#daily-totals) is read from app_rpt, `qso_quiet_seconds` (default 300) for the quiet on a hub that ends a [QSO](last-heard.md#qsos) or leaves a key-up [unanswered](last-heard.md#unanswered-key-ups), `action_days` for the [action log](action-log.md) (default 90) |
| `[scheduled_links]` | `end_pause_minutes` (default 3) and `end_limit_minutes` (default 180): how long nobody may have keyed up before a [scheduled link](scheduled-links.md#the-end-waits-for-a-pause) ends, and how long after its end time it goes anyway. `end_local_minutes`, from versions up to 1.2.0, is ignored with a line in the log. `alert_lead_minutes` (default 2): how long before a start its [spoken warning](scheduled-links.md#what-it-says-on-the-air) plays. Only for sites with node roles |
| `[sessions]` | `enabled` (default `no`) and `keep_days` (default 90) for [connection history](connection-history.md), which stores the IP address of every link; `isp_database` (default `dbip-asn-lite.mmdb` in the data folder) for [each session's ISP](connection-history.md#isp); `isp_names` (default none), one indented `Full name = Short name` line each, for your own [ISP short names](connection-history.md#short-names) |
| `[admin]` | `enabled`, `config_dir` (`/etc/asterisk`), `log_file`, `helper` |
| `[sounds]` | `directory`, `voices` (Piper `.onnx` models), `asl_tts` (`/usr/bin/asl-tts`, from asl3-tts 3.0 or later), `default_voice` (default none: the first installed voice by name; see [Voices](announce.md#voices)), `sox`, `max_chars`, `uploads` (`yes` offers saving, uploading and editing messages with the admin tools off, on a site with roles; see [Announce](announce.md)), `message_template` (default none: what a new message in Announce starts with, on a site with roles, e.g. `QST from the {club}. … This is {callsign}.`; see [Opener, closer and callsign](announce.md#opener-closer-and-callsign)) |
| `[system]` | `services` to show on the Admin page's [Status](admin.md#status) tab |
| `[dvswitch]` | `file` with the DVSwitch bridges and talkgroups (default `dvswitch.ini`, see [DVSwitch](dvswitch.md)); `restart` (default `no`: `yes` offers admins the bridge restart with the admin tools off, through [a sudo rule that allows only that](dvswitch.md#restarting-the-bridge-with-the-admin-tools-off)) |
| `[web_sdr]` | `url` (the address of a Web SDR, your own or someone else's; without it the feature is off), `name` (what to call it; default: its own name), `access` (`everyone`, the default, or `login` for people who are logged in only; anything else counts as `login`); see [Web SDR](web-sdr.md) |

## Node roles, labels and operators

These `nodes.ini` keys describe a linked network: hubs that other nodes join, and repeaters that join them. See [the feature](features.md#node-roles-labels-and-hub-membership). A site that sets no `role` anywhere sees the page as before, `label` included (it names the node's button in the node bar only).

| Key | Values | Meaning |
| --- | --- | --- |
| `role` | `hub`, `repeater` or `bridge` | `hub`: a node others join, often with no radio of its own. `repeater`: a node with a radio that joins hubs. `bridge`: a node with no radio that carries one digital talkgroup into the hub it dials (DVSwitch), shown as a card in that hub ([bridges](features.md#bridges-in-their-hub)); bridges alone don't turn the network view on. Any other value is ignored with a warning in the log. |
| `label` | text | The name the page uses for the node, with its number kept beside it. Two nodes may have the same label: the page adds a suffix to tell them apart (see `frequency`) |
| `operator` | text, e.g. `VRA` | For a repeater, hub or bridge another group owns: shown as a tag after its label. A hub with this tag is a partner hub, which managers can join to a club hub, drop, or link to an outside node ([ADR 0004](adr/0004-a-partner-joins-through-its-own-hub.md)) |
| `control` | `direct` (default) or `hub` | Repeaters: how [Link to, Remove and Disconnect](features.md#manager-verbs-link-to-add-remove-disconnect-undo) reach it. `direct` sends the link commands to the repeater's own AMI login; `hub` has the hubs dial and drop it, for repeaters whose login is read-only (such a repeater can only be linked to a hub, and Disconnect drops only its hub links, leaving any links it made itself; Link to leaves those too) |
| `key_events` | `yes` (default) or `no` | Repeaters: count local RF key-ups from app_rpt's AMI key events, exact however short, on a session of their own ([exact key-ups](features.md#exact-key-ups-from-key-events)). The login needs `read = call` in `manager.conf`. `no` counts them from polls only. Means nothing on other nodes |
| `rx_meter` | `no` (default), `usbradio` or `simpleusb` | Repeaters: show an [RX level meter](features.md#rx-level-meter-on-repeater-tiles) on the tile while RX is keyed, read from the named USB driver's `RxAudioStats`. Through `allstar-ami-gate`, its `[rx_audio_stats]` section must be on. Means nothing on other nodes |
| `frequency` | text, e.g. `146.940` | A repeater's output frequency, shown as written on its tile, on a line of its own above the number, after the name in hub rows ("`VRA` 1996 · Valley · 146.940"), after the name in Last heard and a hub's "On the air" line, and on the repeater's node button, above the tiles or in **Settings** → **Nodes** ("`VRA` Valley 146.940", [labeled node buttons](features.md#labeled-node-buttons)); MHz is implied. Up to 16 characters: a longer value is ignored with a warning in the log. Public, like the label, so it shows to everyone who sees the page, `public = limited` included ([repeater frequency and tone](features.md#repeater-frequency-and-tone)). When another node has the same label, the decimals of the first decimal number here tell the two apart: `146.940` makes it "Ridge Hill .94" ([repeaters with the same name](features.md#repeaters-with-the-same-name)). Unset shows just the number |
| `tone` | a CTCSS tone, e.g. `100.0`, or a DCS code, e.g. `D023` | A repeater's access tone, shown after its frequency on its tile ("146.940 · PL 123.0") and in hub rows ("`VRA` 1996 · Valley · 146.940 · PL 123.0"); a DCS code shows as "DCS 023". A CTCSS tone is in hertz with at most one decimal place, from 67.0 to 254.1 (`100` reads as `100.0`); a DCS code is `D` and three octal digits. Anything else, such as `PL 100.0`, is ignored with a warning in the log. Public like the frequency, `public = limited` included. Unset shows no tone, or the directory's with [`tones = asl`](#tones-from-allstarlinks-directory); a tone set here wins over the directory's |
| `timeout` | a whole number of seconds, e.g. `180` | The node's own time-out: how long it transmits without a break before it stops. It isn't a limit for each person: app_rpt counts [across talkers](features.md#network-map-time-out-warning), linked traffic included. On the [network map](features.md#network-map), the node's card then warns for the last 30 seconds of that count (its second half, for a value of 30 or less), and says "Timed out" when the node does. Set it to the same number as the node's own time-out: app_rpt's is `totime` in `rpt.conf`, which is in milliseconds (`totime = 180000`, its default, is `timeout = 180`), and a repeater controller with a shorter one of its own cuts first. The dashboard asks the node about its time-out timer (`NodeStat`) about once a second while it transmits or is timed out; a read-only AMI login allows that. Where the node refuses it, the warning can come early. On a node with `role = hub` it has no effect, since a hub's own time-out doesn't stop audio between its links, and the log says so at startup. It changes nothing on the node and isn't read from it. It works on a site with no roles too. Anything else than a whole number above 0 is ignored with a warning in the log. Public, `public = limited` included, and on the map alone. Unset, nothing warns |
| `max_behind` | a whole number, e.g. `2` | Hubs: makes the hub an [open hub](features.md#open-hubs). A Visitor or Member that brings more nodes behind it than this, while it is its only outside link or in its first 10 seconds, is dropped. `0` lets in single nodes only. Private numbers (below `[database] private_below`) and nodes on the far end's own callsign don't count. Anything else than a whole number is ignored with a warning in the log. Never sent to the page, logged in or not. Unset, the hub isn't watched. Means nothing on other nodes |
| `behind_exempt` | node numbers, comma or space separated, e.g. `1981, 1982` | Open hubs: far ends you approve by hand, such as a friendly hub that brings its own network. The open hub never drops them, whatever is behind them, loops included, and logs nothing for them; a loop through one gives the hub a ⚠ ([exempt nodes](features.md#open-hubs)). Only this hub's list counts: the same node is watched on another open hub that doesn't list it. Anything else than a node number is ignored with a warning in the log. Never sent to the page, logged in or not. Unset, nobody is exempt. Means nothing on a node without `max_behind` |
| `network` | text, e.g. `Example Net` | Bridges: the digital network the bridge links the hub to. Its card says "DMR link to Example Net", naming the modes in `carries` ("Link to Example Net" without them) ([what a bridge carries](features.md#what-a-bridge-carries)). Public, like the label, `public = limited` included. Set on a node that isn't a bridge, it is ignored with a warning in the log |
| `carries` | entries, comma separated, each starting with its mode, e.g. `DMR TG 64999, YSF DG-ID 20` | Bridges: what the bridge itself carries (its DVSwitch side), one line each on its card as written. The first word of each entry is its mode, and the card's line above them names the modes in this order, each once: "DMR/YSF link". Public like `network`; ignored with a warning on a node that isn't a bridge |
| `bridged_to` | entries, comma separated, e.g. `YSF DG-ID 20` | Bridges: what the network on the far side bridges onto the bridge's talkgroup, one line each on its card: "Bridged to YSF DG-ID 20". Public like `network`; ignored with a warning on a node that isn't a bridge |
| `talkers` | a folder's full path, e.g. `/var/log/mmdvm` | Bridges: the folder of the bridge's MMDVM_Bridge log (its `FilePath` in `MMDVM_Bridge.ini`), on the dashboard's own machine. The dashboard reads who talks on the digital side from it, and Last heard, the bridge's card and the map name them: "N0CALL via DMR" ([digital talkers](features.md#digital-talkers-on-a-bridge)). The names go to everyone who sees the page, `public = limited` included; the path is never sent to it. Needs `[history] enabled = yes` (the default) and a hub or repeater on the site. Give each bridge the log of its own MMDVM_Bridge. A path that isn't a full one is ignored with a warning in the log, as is the key on a node that isn't a bridge. Unset, no log is read and nobody is named |
| `club` | text, e.g. `Hub Demo Radio Club` | The club name that messages and the alerts of [scheduled links](scheduled-links.md#your-own-words) say on this node in place of `{club}` ([Opener, closer and callsign](announce.md#opener-closer-and-callsign)). Text with `{` or `}` in it is ignored with a warning in the log. Sent only to users who may play on the node, like the next two |
| `callsign` | one callsign, e.g. `N0HUB` | The callsign that messages and the alerts of [scheduled links](scheduled-links.md#your-own-words) say on this node in place of `{callsign}`, letter by letter. Standard alerts end with it. Anything else than one callsign is ignored with a warning in the log. `[site] callsign` isn't used instead |
| `message_template` | text | What a new message starts with when Announce is on this node. Unset: the `[sounds] message_template` of `asl-rm.ini` |

Once any node is a hub or a repeater:

- The page lists nodes in this file's order (each stanza, then the nodes in its `multinodes`), not by node number.
- Card titles, connection rows and the node pickers show the label first, then the number: "Ridge Hill · 1990 · N0RDG Ridge Hill 146.640". Hub rows and Last heard put the tag first, then the number, then the label: "`HDC` 1990 · Ridge Hill" ([features](features.md#tags-first-in-hub-rows-and-last-heard)).
- Each repeater's card says which hubs it is in, read from its live links: a repeater is in a hub while it has an established link to a node whose role is `hub`. Membership is never configured. "Not in a hub" shows in red, unless the repeater dialed an outside node itself: then it reads "On 1983 N0NET" in the usual color.
- The main column becomes a [repeater strip and hub cards](features.md#repeater-strip-and-hub-cards): a tile per repeater with RX and TX lamps, then a card per hub with its repeaters and outside connections. With the [network map](features.md#network-map-full-repeater-cards) on, the strip goes and each repeater's card is on its hub's map. A repeater's full card shows only while something about it is unusual; nodes with no role keep their cards.
- While anyone has the page open, ASL Repeater Manager polls every hub and repeater, whichever cards are shown, so membership stays current with the last-heard log turned off.
- Repeaters are polled every 0.4 s whatever their `pollinterval`. Their local key-ups come from [key events](features.md#exact-key-ups-from-key-events), and polls fill in while those aren't coming. Nodes are polled in one cycle, so the other nodes go at 0.4 s too.
- With `site_tag` set in `[site]`, every node with a role and no `operator` shows that tag after its label, wherever a partner's operator tag shows ([site tag](features.md#site-tag)). It is only a label: the nodes stay your own (class Club) and don't become partners.
- Last heard reads by origin, with a **Via** column: "Ridge Hill RF" via "Hub" (see [Last heard](last-heard.md)).
- Operators and admins get Link to, Add, ✕ (remove), [Unlink](features.md#unlink-in-a-hubs-menu) and Disconnect on the tiles (in each tile's menu) and hub cards, with Undo ([manager verbs](features.md#manager-verbs-link-to-add-remove-disconnect-undo)). With the map on there is no Add: a hub's Link to brings in our nodes ([more](features.md#network-map-link-to-brings-in-our-nodes)).

Nodes listed in `multinodes` share their stanza's AMI login and have no section of their own. To give one a role or label, add a section named after its number with no `host`; it keeps using the login of the stanza that lists it, so there is still one AMI connection per host for polling (a host with repeaters opens a second one for [air time](features.md#air-time-from-app_rpt) and a third for [key events](features.md#exact-key-ups-from-key-events)):

```ini
[1993]
host = 127.0.0.1
user = admin
pass = change-me
role = hub
label = Hub
multinodes = 1994,1995

[1994]
role = hub
label = Event 1

[1995]
role = hub
label = Event 2

[1990]
host = 192.0.2.10
user = readonly
pass = change-me
role = repeater
label = Ridge Hill
```

Only `role`, `label`, `operator`, `control`, `key_events`, `rx_meter`, `frequency`, `tone`, `timeout`, `max_behind`, `behind_exempt`, `network`, `carries`, `bridged_to`, `talkers`, `club`, `callsign` and `message_template` are read from such a section. A hostless section whose number isn't in any `multinodes` is ignored with a warning. Older versions of the dashboard skip these sections, so the file still loads there.

The `exclusive` key was removed: a repeater or partner hub sits in at most one of the site's hubs ([ADR 0006](adr/0006-a-node-sits-in-one-hub-hubs-join-hub-to-hub.md)). An old `exclusive = no` still loads and is ignored, with a warning in the log.

The root helper that saves files works only in fixed folders: `/etc/asterisk`, `/etc/asl-rm`, and `/usr/local/share/asterisk/sounds`. You can point `[admin] config_dir`, `[sounds] directory`, or the config file itself (`--config`, `ASL_RM_CONFIG`) somewhere else, and ASL Repeater Manager will read from there, but the dashboard then refuses to save those files, restore them from a settings backup, or save and delete announcements. Playing existing sounds still works. See [Admin](admin.md).

## Callsign names

With `callsign_lookup = callook` in `[database]`, the dashboard looks up the callsigns on the page at [callook.info](https://callook.info), which serves the FCC's license data:

```ini
[database]
callsign_lookup = callook
```

- **What shows:** an app user (a link with a callsign instead of a node number) gets its licensee's name and place on a second line, as in "Jane Q Doe, Ridge Town UT", in hub rows, node cards, Last heard and the details of a node on the [network map](features.md#network-map-a-nodes-details). A node shows its owner's name, from the callsign in its directory entry, on hover ("Owner: Richard Roe").
- **An owner's name as text:** in the same places, an outside node has its owner's name on a second line too ("Richard Roe"), where a phone can show it. On a site with node roles these are the Members and Visitors; on a site without roles, every outside node. A Linked node keeps the name on hover only, since many stations can be behind it and the name would read as whoever is talking. So do your own nodes and your partners'. The line has no place: that is the license's mailing address, which needn't be where the node is.
- **What is looked up:** only the callsigns of the links the dashboard sees and, when the service starts, of the 200 different talkers heard last in Last heard (a talker counts once, however often it was heard), never anything a visitor asks for. Only US callsigns are asked; any other call, or one callook doesn't know, shows nothing.
- **Pacing and the cache:** one request at a time, at least 2 seconds apart. Each answer, "not found" included, is kept 30 days in `callsigns.db` in the data folder, so a restart asks nothing new. Only the name and the city and state are kept, never the street address. The cache isn't in the settings backup; it fills again from callook.
- **When callook fails:** the log gets a warning, no name shows, and that call is tried again an hour later (any other call after five minutes).
- **Who sees names:** everyone who may watch, except someone who isn't logged in with `public = limited`, who gets callsigns without names. See [Who sees what](users.md#who-sees-what).
- **Off** (the default, or any value other than `callook`): nothing is asked, stored or sent. It is off by default because it fetches from the internet. Demo mode never asks callook; it shows only names already in the cache.

## Tones from AllStarLink's directory

With `tones = asl` in `[database]`, the dashboard fills in the PL tone of every node AllStarLink's directory lists, other people's nodes included:

```ini
[database]
tones = asl
```

- **Where tones show:** on your own repeaters' tiles and hub rows that have no `tone` in `nodes.ini`, as a set `tone` does ([above](#node-roles-labels-and-operators)); on hub rows for outside nodes, after the node's description ("`Member` 1981 · N0OUT Home station Elsewhere · PL 88.5"), and in a node's details on the [network map](features.md#network-map) when it is on. On a site with no roles, each node card's link rows show it after the description the same way. A DCS code shows as "DCS 023".
- **Where they come from:** AllStarLink's `mapData` at stats.allstarlink.org, which lists each node with its callsign, place, description and tone. The tone goes through the same check as `tone` in `nodes.ini`, after a leading `PL` or a trailing `Hz` is dropped; a blank or unreadable tone is no tone. Each download logs how many nodes it lists and how many have a tone.
- **`nodes.ini` wins:** a node's own `tone` is shown even when the directory has another.
- **Once a day:** the download (about 800 KB) is kept as `asl-mapdata.tsv` in the data folder and fetched again when it is a day old, so a restart inside the day asks nothing. AllStarLink allows one `mapData` request a minute per address; the dashboard asks once a day, only from its own background loop, never for a visitor.
- **When AllStarLink fails** (no answer, an error status, or a page with no nodes in it): the log gets a warning, the last copy stays in use, and the download is tried again an hour later.
- **Who sees tones:** everyone who may watch, including someone who isn't logged in with `public = limited`. Tones are on the air for anyone to hear, like a frequency.
- **Off** (the default, or any value other than `asl`): nothing is fetched, stored or sent, and the page shows only `nodes.ini` tones. It is off by default because it fetches from the internet. Demo mode never fetches; it reads only a copy already in its data folder.
