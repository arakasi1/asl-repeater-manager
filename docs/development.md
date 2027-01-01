# Development

## Try it

```bash
python3 -m asl_rm
```

Open http://127.0.0.1:8420/ . The shipped config is in demo mode, so the page runs with synthetic nodes and no Asterisk. The first visit asks you to create the admin account.

Requires Python 3.11 or newer and aiohttp (`apt install python3-aiohttp` on Debian).

### The hub demo

A second demo config simulates a linked network, for checking the hub and repeater layout:

```bash
python3 -m asl_rm --config config/hub-demo/asl-rm.ini
```

It has nine nodes with made-up names and private numbers:

| Node | Name | What it is |
| --- | --- | --- |
| 1993 | Hub | The hub. Outside nodes, a monitoring node and an app client (Direct client) connect to it |
| 1994 | Event 1 | An event hub on the hub's host (`multinodes`), with one outside node connected |
| 1995 | Event 2 | An event hub that is empty except for two visitors in the last part of every 3 minutes, and a busy session each quarter hour (below). It is an [open hub](features.md#open-hubs) (`max_behind = 2`): the visitor (1984) finds another one (1976, there for 90 s) already on it, links in a node (1977) with two behind it 4 s after it arrives, and is dropped a few seconds later, back the next cycle |
| 1997 | Valley Hub | A partner hub (tag VRA) on the hub's host. It joins the hub for 2 minutes of every 3, and an outside station (1985) sits on it and talks once a minute |
| 1990, 1991, 1992 | Ridge Hill, Mesa Peak, Canyon Point | Repeaters linked into the hub |
| 1996 | Valley | A partner repeater (tag VRA), always in Valley Hub |
| 1988 | DMR Bridge | A [bridge](features.md#bridges-in-their-hub) on the hub's host, dialed into the hub. Someone made up talks on its DMR side for two seconds of each minute, a different [digital talker](features.md#digital-talkers-on-a-bridge) each time |

Traffic follows a one-minute script: RF key-ups on the repeaters that echo across every linked node, outside talkers and the app client on the hub, IDs, a talker in each event hub, a kerchunk of about 1 s, and two repeaters keyed at once. The repeaters have read-only AMI logins in the simulation, so commands sent to them fail with `Error: command was rejected`, as on a real site whose repeater logins are read-only. Their `control = hub` has the hubs dial and drop them instead. Commands to the hub, event hubs and Valley Hub are accepted, and in the hub demo link commands (connect, monitor, disconnect, disconnect all) change the simulated links, so Link to (and Add, with the map off), ✕, Disconnect and Undo show on the page; a restart puts the links back. The stock demo's links never change.

Its `nodes.ini` gives every node a `role` and `label` (the event hubs through hostless sections, see [Configuration](configuration.md#node-roles-labels-and-operators)), so the page shows one **Network** map with each hub as a band and each repeater's card on its hub's band (with the map off, hub cards and the repeater strip above them): Hub, Event 1, Event 2 (a slim box at the end of the map while it is empty; with the map off, a card collapsed to one line) and Valley Hub, with Ridge Hill, Mesa Peak and Canyon Point in the hub and Valley in Valley Hub. While Valley Hub is joined, each hub lists the other as a row, and Valley's key-ups reach the hub's repeaters. An RF key-up lights that repeater's RX and "TX Repeating" and the other repeaters' "TX Network"; Canyon Point's ID lights "TX ID". For 40 seconds in every three minutes Canyon Point leaves the hub for a Linked node it dialed (1986), so its card moves to the map's **Not on a hub** band (with the map off, **Standalone repeaters**), reading "On 1986 N0SWN", and that node's key-ups show in Last heard as "1986 (+40 linked)"; Event 1's Linked node (1983) has 12 nodes behind it. Valley Hub's card has **Link to…** too, which can join it to a hub or take it onto an outside node. Event 1 has dialed its Linked node, so **Link to…** on its card asks before replacing it. The repeaters' [health dots](features.md#health-dot-on-repeater-tiles) show green on Ridge Hill, amber on Mesa Peak and red on Valley; Canyon Point publishes no machine stats, so it has none. On the [network map](features.md#network-map-the-talkers-timer) Ridge Hill's and Canyon Point's cards warn before their time-outs, `timeout` 10 and 15, and Ridge Hill times out while Valley Hub is joined.

**The busy session:** for the first four minutes of each quarter hour by the clock (from :00, :15, :30 and :45), Event 2 dials a net (1987) and 33 made-up stations join it, 14 nodes and 19 app users, for checking a crowded hub card and [network map](features.md#network-map). In a window about 1000 px wide both its boxes have more than five rows, so they [scroll](features.md#network-map-crowded-boxes). They join one a second and leave in the last half minute, and the net and seven of them talk each minute. Start the demo a minute after the quarter hour to find it in full swing, or set `CROWD_CYCLE = 240.0` in `asl_rm/demo_network.py` while you work, so that each session follows the last. Only the running demo has it: `LINKS`, which the tests use, doesn't.

**Branches beyond the links:** with `network_map = asl` in its `asl-rm.ini`, the map's [far rings](features.md#network-map-far-rings) read made-up AllStarLink stats (`allstar_stats` in `asl_rm/demo_network.py`) instead of asking AllStarLink, so the **+N** branches work with no network access. Event 1's Linked node (1983) has its net control's hotspot (1950) beyond it, and that has one more node (1953) beyond it, a branch inside the branch; the outside station on Valley Hub (1985) has two (1975 and 1980). The nodes behind the statewide (1986) and regional (1987) nets come in while those are linked. 1950 and 1953 show keyed (dotted) for a minute or so of every three, and so do 1975 and 1980 (both at once for half a minute), and 1952 and 1956 behind the regional net. The crawl treats numbers from `private_below` (1950 here) up as public in demo mode, and keeps its budget, shared limiter and two-minute cache as on a live site, so a node beyond a link can take a minute or two to show it keyed. The repo's config keeps `network_map = local`.

#### The made-up Web SDR

`url = demo` under `[web_sdr]` in its `asl-rm.ini` gives this demo a made-up [Web SDR](web-sdr.md), for the page to connect to without a receiver. It is a WebSocket at `demo-web-sdr/ws/` on the dashboard's own port and sends what a real OpenWebRX+ sends: the same messages in the same order, and a compressed waterfall of nine lines a second. The captures in [`tests/web_sdr/`](../tests/web_sdr/README.md) are the standard for that. It has about a dozen bookmarks of its own on each band, for the Admin page to [copy from](web-sdr.md#copy-the-web-sdrs-own-bookmarks): each list has every case of the checklist, such as two on one frequency, a text mode, one without sound and one without a name. Those that differ from the site's list show once something was copied and then edited.

| Radio | Band | What is on it |
| --- | --- | --- |
| VHF, where a viewer starts | 2 m, 145.7 to 148.1 MHz | Ridge Hill (147.300) and Valley (146.940), a conversation on simplex (146.520), another area's repeater (146.880), a DMR repeater with four callers (147.180) and a weak steady carrier (147.660) |
| VHF | 70 cm, 442.976 to 445.024 MHz | Another area's repeater (444.350) |
| UHF | 70 cm, 447.4 to 449.8 MHz | Mesa Peak (448.500) and another area's repeater (449.300) |

- **The site's repeaters** are on the air exactly while they transmit in the demo, at the `frequency` in `nodes.ini`. Canyon Point has none there, so it isn't received. The others keep to scripts of their own (`STATIONS` in `asl_rm/demo_air.py`).
- **Who is on the air, and how strong,** comes from one place, `Air.signals` in `asl_rm/demo_air.py`.
- **Sound** (`asl_rm/demo_sound.py`) is made for each viewer who asked for it: two tones in turn for an FM signal, other ones on each frequency, hiss for nobody, and next to nothing for the steady carrier. The DMR repeater is tones in DMR and hiss in FM. It goes by the squelch, mode and filter a viewer sets, drops the rest of a message after a setting it won't take, and plays on for 0.4 seconds after the squelch closes, all as a real one does. Four times a second it sends how strong the channel is (`smeter`), by the sum that its squelch goes by.
- **Who calls on the DMR repeater** is said to a listener in DMR, in the messages a real one sends (`metadata`), while the signal is there: three callers with a name and one with only a number, and at the end of each round one in each slot at once (`Call` in `asl_rm/demo_air.py`).
- **A viewer moves itself** to the other radio with `setsdr`. As on a real one, `selectprofile` changes the band for everyone on that radio, which the dashboard's page never sends.
- **Who may connect:** whoever gets the Web SDR's address. To anyone else, and outside demo mode, the address doesn't exist. It takes 20 viewers, like a real one, and tells the next that it is full.
- **It makes lines only while someone watches,** one for each radio however many watch it. On a desktop computer the whole demo took about 5% of one processor with no viewer, and about 7% with one. Each listener adds about 1%: ten took 18% in all.

**Its own page,** at `demo-web-sdr/` and behind **Web SDR's page ↗** in the dock, says how it is now and has a button for each state a real one can be in. Each button is also a plain request:

```bash
curl -X POST http://127.0.0.1:8701/demo-web-sdr/full
```

| Request | What it does |
| --- | --- |
| `band` | VHF goes from 2 m to 70 cm, or back. Once a second at most |
| `busy` | 15 places are taken by nobody, so that with one viewer fewer than a quarter are free |
| `full` | Everyone connected is sent away as full, and so is whoever comes. A real one lets those who are there stay |
| `ban` | Bans the address the request comes from, and no other, for 5 minutes. As on a real one, only the newest of its connections is told, and the others just close |
| `radio` | VHF stops working and its viewers are moved to UHF. Once more, and there is no radio left |
| `silent` | Everyone stays connected, and no waterfall comes |
| `stop` | Everyone is disconnected, and nothing answers but the page |
| `start` | Everything works again, and nobody is banned |

They act for everyone connected, the ban aside, and last until `start` or until the demo stops. They are for whoever may connect, and another site's page can't press them. Ten seconds after the last viewer has left, each radio is back on its usual band.

Start the demo without it with `tools/demo.sh start hub 8701 --set web_sdr.url=`, or add it to the stock demo with `--set web_sdr.url=demo`.

#### History and accounts

[Connection history](connection-history.md) is on in this demo (**History**, then **Connections**); the hub's simulated allowlist lists 1981 and N0APP, so they are Members, Valley and Valley Hub are Partners, the repeaters are Club and the rest Visitors.

It keeps its users and history in `data/hub-demo/`, apart from the stock demo's. Run it on another port with `--port` to keep both open.

### Throwaway demos for checks

`tools/demo.sh` starts a demo on a copy of `config/`, with its own empty data folder, so you can run several side by side or change a setting without touching the repo:

```bash
tools/demo.sh start hub 8701 --public none    # or: start stock 8700; --data data/hub-demo seeds users and history
tools/demo.sh start hub 8702 --set site.network_map=no --set server.public=limited
tools/demo.sh login 8701 operator             # creates demo-operator if needed, prints the session cookie
tools/demo.sh list
tools/demo.sh stop 8701
```

`--set SECTION.KEY=VALUE`, as often as needed, writes a setting into the demo's copy of `asl-rm.ini` before it starts: it replaces the key in that section, or adds the key or the section if the ini lacks it, and keeps the comments. `site.network_map=no` turns the map off, `site.network_map=asl` shows **+N** branches from made-up AllStarLink stats, and `--public X` is short for `--set server.public=X`.

A demo stops by itself after 4 hours, so a forgotten one doesn't run for days; `start` prints when. `--for HOURS` changes that (`--for 0.5`, or `--for 0` to keep it until `stop`).

It runs the code of the checkout it lives in, keeps its files under `$ASL_RM_DEMO_STATE` (default `/tmp/asl-rm-demos/<port>/`), and stops a demo only by the PID it saved, once it has checked that the PID is still a demo on that port.

### Checking the network map's drawing

`tools/map-check.sh` puts the network map of a running hub demo in states the demo doesn't show (each kind of talker, crowded and wrapped boxes, joined hubs, open branches) and holds rules to the lines on the page: none cross or run too near a card, everyone has one line to their hub, with its joint on its end, and colors and arrowheads match the audio. Run it after any change to the map; it needs `node` and `playwright-cli`.

```bash
tools/demo.sh start hub 8701
tools/map-check.sh 8701                                    # every state at 1440, 390 and 360 px, under a minute each
tools/map-check.sh 8701 --cases linked,star --widths 1440  # --list names the states
tools/map-check.sh 8701 --theme light --reduced --shots /tmp/map   # a theme, reduced motion, a picture of each state
```

It keeps the demo's Web SDR from the page, which would cover part of the map. `--web-sdr` leaves it in.

It prints each failure with its width, state, rule and lines, and exits 1 if there are any, or 2 if it couldn't check: wrong usage, or a demo or browser it can't use. A state that can't be set up on the page is a failure too. A line starting with `known` is a fault we know of, with the reason, and doesn't count; one that got worse, or is on other lines, does. The demo's own traffic doesn't matter, since the page gets the made-up messages in its place.

The test suite checks part of this without a browser, on every commit: `tests/test_map_layout.py` runs the map's layout scripts in plain `node`, for a map with cards and for the section map of a site without hubs. It skips without `node`. The states and widths:

- all of the map check's states, at the same three widths, on both maps;
- on the section map also `SECTION_STATES` (`tests/map_layout/check.js`), two talkers in a box that scrolls and a talker beside an open branch, some for the phone form alone, and with each crowded box scrolled all the way down in small steps;
- `branches-three` at more widths of the map, where its lines have the least room (`BRANCH_STAGES` in the test);
- and only for where each node is, not for the rules: `MORE_STATES` in `check.js`.

What each kind of check is for:

- **The node tests check** where things go: no two lines cross, share a stretch or come too near each other or a card; each repeater, box and talker has the lines it should, and they lead to its hub; nothing sticks out of the map or is on top of something else; and a crowded box scrolled to a place has the lines a new layout there has. A fault that is known and not fixed yet is in the test's `KNOWN`, and one that no longer happens fails until it is taken out.
- **The map check is still needed** for what only a browser has: the real fonts and the cards' real sizes (the node tests use fixed ones), colors, arrowheads and joints, dashes that move, slides, and what the CSS does to all of it. The section map has no check in a browser, so look at that yourself.

```bash
python3 tests/run_file.py test_map_layout.py               # a few seconds
```

To add a state, name who is on which hub in `tools/map-check/states.js`, and both check it; to add a rule, write a function in `tools/map-check/rules.js`, or in `tests/map_layout/check.js` for one about the layout alone. Look at the `--shots` picture of a new state: the rules can't tell that it shows what you meant. Widths far over 1920 px leave nothing to wrap or scroll, so those states fail there.

### What a change did to the page

`tools/page-diff.sh` compares the page of a base commit with the working tree's, uncommitted changes included. Use it wherever the stock demo, or the hub demo with the map off, must look unchanged. It needs `git`, `curl`, `node` and `playwright-cli`.

```bash
tools/page-diff.sh main stock                                    # at 360, 768 and 1280 px, about half a minute
tools/page-diff.sh main hub --set site.network_map=no --role operator
tools/page-diff.sh main hub --widths 390,1440                    # with the map, about half a minute a width
```

It starts a demo of each on a free port, with the same `--set` settings and without the hub demo's Web SDR (`--set web_sdr.url=demo` puts it in; its live picture isn't in the recording both pages get), loads both pages in Chromium and compares every element: its tag, attributes (classes and `hidden` among them), text, size and computed style (`display`, colors and spacing among them), its `::before`, `::after`, `::marker`, `::placeholder`, `::backdrop` and file button, what a script set that no attribute shows (`live`: an input's value, a ticked box, a chosen option, the focus, how far a box is scrolled), and how far the page runs over sideways. For each width it prints "same", or the first 40 differences with their paths, and it exits 0 if all are the same, 1 if any differ, or 2 if it couldn't check. Then it stops both demos and the browser, on Ctrl-C too. Without `--role` nobody is logged in. Where an element only moved, it says so if nothing else differs, since any other change moves what comes after it.

The demo's traffic never shows as a difference: both pages get the same recording of the working tree's demo, once it has sent a snapshot of every node, and the same clock. So it doesn't see:

- a change in what the server sends over the socket or answers to a request, since the base's page gets it too. Only the startup data (`/api/bootstrap`) is each demo's own. A last line says so when `asl_rm/` or `config/` differs from the base;
- anything that takes a click, the mouse or the keyboard (an open dialog or menu, hover and focus styles), or another theme than the default. It reads the page as it loads, in whatever state the demo's traffic is in just then;
- movement (an animation is read as it comes to rest, though a changed `transition` or `animation` setting shows), so not what its `@keyframes` say either;
- the styles of `::selection`, `::first-line`, `::first-letter` and the `::-webkit-` parts, such as a slider's thumb or a scrollbar;
- what is inside an image or font file, what a script draws on a canvas, and what is in the page's `<head>` apart from its title.

### Checking the Web SDR dock

`tools/web-sdr-check.sh` opens a running hub demo in a browser, in many windows, and checks the [Web SDR dock](web-sdr.md#the-dock), [a phone's page](web-sdr.md#on-a-phone) and the Admin page's tab. Run it for every change to any of them, in all three browsers and with the map on and off:

```bash
tools/web-sdr-check.sh 8701                                       # a demo from tools/demo.sh start hub 8701
tools/web-sdr-check.sh 8701 --browser webkit --shots /tmp/dock    # firefox or webkit; --shots writes pictures to look at
tools/web-sdr-check.sh 8701 --only paused,busy                    # just these parts
```

| Part | What it checks |
| --- | --- |
| `opens`, `remembers` | What shows, in both themes; hiding, height and what the browser remembers |
| `room`, `small` | The room it leaves on the page, at six window sizes |
| `absent` | Where it must not be: a phone, full pages, the pop-out map, Stats |
| `band`, `radios`, `moves` | Somebody else changes the band; several radios, one that fails and one that never comes; both under a listener |
| `ends`, `states`, `pressed` | Connections that end, what it says when there is nothing to show, **Try now** and who gets **Check the setup** |
| `turns` | However fast somebody clicks, connections are 2 seconds apart |
| `hidden`, `paused`, `rests`, `busy`, `expires` | When it lets go and comes back (hours pass in a moment, by the browser's clock), and a login that ends |
| `listens`, `aims`, `hushed` | A click plays what is there and **Stop** ends it; the frequency under the mouse, a finger and the keyboard; the volume, a browser that stops the sound, and the alerts' chime |
| `squelches`, `modes`, `calls` | The squelch, the mode menu, and who talks on a digital frequency, at six widths and without anything moving |
| `crowd`, `bookmarks` | Names close together, and up to 200 bookmarks |
| `phone`, `phoneleaves`, `phonelist`, `phonestates`, `phonecalls` | A phone's page, with a phone's size, touch and pixels, upright and on its side |
| `listed`, `copies` | The Admin page's list of bookmarks, two admins at it, and the copy of the Web SDR's own |
| `nonsense`, `frames` | What makes no sense from the Web SDR, and that it draws only in the browser's frames |
| `own` | The made-up one's own page |

It takes about three minutes, prints what is wrong, how many checks there were and how long each part took, and exits 0, 1 if anything is wrong, or 2 if it couldn't check. It presses the buttons of that demo's made-up Web SDR, for everyone on it, and ends with `start`. Parts that leave it alone run side by side, three at a time. Run one browser at a time: where the computer can't keep up, waits run out. An automated browser shows every tab, so a hidden one is imitated.

Sound is measured, not listened to: all that the page would play goes through a tap instead of to the speakers (`tools/web-sdr-check/sound.js`), so a run is silent. It checks that the tone of the signal that was clicked comes out, that there is nothing after **Stop**, at volume 0, before any click and on an empty channel, that the squelch opens for who talks and shuts after them, and that the alerts' chime still sounds.

What needs no page is tested in plain `node` on every commit (`tests/test_web_sdr_*.py`, skipped without `node`; `tests/web_sdr_page/run.js` has the scripts):

- decoding the waterfall and the audio, and laying it end to end for a sound card whose clock is off;
- adding up settings, what a connection does and may send, and odd values in everything a Web SDR sends, since none may hang the page or break it;
- when the page connects, tries again, lets go and gives up, on a made-up clock, also with 60 pages on one Web SDR;
- that nothing plays without a click in any state, where the squelch sets itself beside busy neighbors, at the band's edge and after a change of gain, and what is said of a digital call and what never is;
- placing frequencies and up to 200 bookmarks;
- what **Check** finds and says, and how a copy reads, sorts and ticks the Web SDR's own bookmarks.

### A real Web SDR to try things on

`tools/openwebrx.sh` runs a real OpenWebRX+ in Docker on your machine, with two made-up radios, so that what the dashboard relies on can be tried without a receiver and without disturbing anyone's. Use it by hand: it isn't part of the tests, GitHub's runs or the package. It needs `docker`, and `python3` with numpy and aiohttp. The first start downloads the image (about 400 MB).

```bash
tools/openwebrx.sh start 8073                                # its page is on http://127.0.0.1:8073/
tools/openwebrx.sh start 8073 --set fft_size=8192 --for 1    # one of OpenWebRX's own settings; stop after an hour
tools/openwebrx.sh ask 8073                                  # puts every question to it, about 13 minutes
tools/openwebrx.sh ask 8073 stop level                       # only these; tools/openwebrx.sh ask --list names them
tools/openwebrx.sh stop
```

- **On the air:** the VHF radio has a 2 m band (146.9 MHz, 2.4 MS/s) with a steady FM signal, one that comes and goes, a DMR and an M17 call, a weak carrier and an empty channel, and a 70 cm band. The UHF radio has one band. Frequencies, tones and the Web SDR's own bookmarks are in `tools/openwebrx/bands.py`.
- **`ask`** prints what was seen, and nothing passes or fails: whether a closed squelch ends the audio, what a band change does to a listener, how the waterfall's level compares with the squelch's, when an address is banned. Ask again after changing the image.
- **The captures** in [`tests/web_sdr/`](../tests/web_sdr/README.md) came from it. `tools/openwebrx.sh capture PORT` writes them again, in about 3 minutes.
- **It keeps to itself:** it listens on this machine only, and its containers have a network of their own without internet. They use at most 5 processors and 2 GB, and stop by themselves after 4 hours. `stop` removes all but the image, which is pinned by digest in the script. Everything it makes in Docker has a name starting with `asl-rm-openwebrx`.
- OpenWebRX is AGPL and this project is MIT, so run it, but copy none of its code.

## Tests

```bash
python3 -m unittest discover -s tests   # one file after another
tests/run.sh                            # the same tests, one process per file, in parallel
```

`tests/run.sh` finishes in about a fifth of the time and prints only the failing files' output. It also lowers scrypt's work factor for its own processes (`tests/run_file.py`), since creating and logging in test accounts at full strength was a third of the suite's CPU time; the plain `unittest` command runs at full strength. `TEST_JOBS` sets how many files run at once. To run one file, use `python3 tests/run_file.py test_sounds.py`, or `gate/tests/test_reload.py` for one of the gate's.

`tests/run.sh` also runs the [AMI gate](../gate/README.md)'s tests. The first command above doesn't; run them alone with `cd gate && python3 -m unittest`.

The package build and the GitHub workflows run the suite in bare Debian containers, without git, node or a browser. A test that needs one of them must skip when it's missing (`shutil.which`).

A pre-commit hook runs the checks before each commit: the spelling check (below), the pyflakes checks (`python3 -m flake8 --select=F`, the gate included), `node --check` on every script in `web/js/` and the folders of `tools/`, and the test suite through `tests/run.sh`. Turn it on once per clone with `git config core.hooksPath .githooks`. `tests/test_registries.py` checks the lists that are easy to forget: every database is in the settings backup, every script and stylesheet is in `ASSETS`, and every write route has an action-log name.

**Spelling:** the same setting turns on a `commit-msg` hook, and both hooks run `.githooks/spelling.py`, which stops a commit that adds a common British spelling, in a line or in the message, and prints the file, the line and the American form. Lines that were already there, only moved with a renamed file or only indented again, don't count, nor do URLs and the comments git strips from a message. Git runs neither hook for the commits a rebase rewrites or a cherry-pick makes, and a `git merge` without conflicts doesn't run `pre-commit`, so check those before a push, or in the rebase itself:

```bash
python3 .githooks/spelling.py since github/main     # lines and messages of every commit after github/main
GIT_SEQUENCE_EDITOR=: git rebase -i --autosquash --exec 'python3 .githooks/spelling.py since HEAD~1' --exec tests/run.sh <base>
```

`commit-msg` runs after the test suite, so try a long message first: `.githooks/commit-msg message.txt`. A name that has to keep its spelling (a library's, or one of ours that already ships) goes in `ALLOWED` in the script, in the same commit. The script and `tests/test_spelling.py` are the only files not checked.

**Landing a ticket:** when several tickets are built side by side, each on its own branch, land each one on the integration branch like this, so both hooks run on the combined code. A fast-forward or a clean `git cherry-pick` runs neither. The working tree must be clean first, and the ticket must be one commit, since only the branch's last commit is taken:

```bash
git cherry-pick -n <ticket-branch> && git commit -C <ticket-branch>
```

- The commit keeps the ticket's message and author, and costs one suite run, even where a fast-forward was possible.
- If a hook stops it, the branch hasn't moved and the change is still staged. `git reset --hard` drops it, along with any other uncommitted change to tracked files.
- On a conflict nothing is committed: resolve it, `git add` the files and run the `git commit -C` half, or drop it with `git reset --hard`.
- The ticket branch needn't be rebased and tested again before it lands. A page change that lands on a moved tip still needs its browser check there.
- The landed commit has a new hash, so deleting the ticket branch takes `git branch -D`.

## Building the package

```bash
sudo apt install debhelper python3-aiohttp python3-maxminddb
./deploy/build-deb.sh              # both suites
./deploy/build-deb.sh bookworm     # Debian 12 only → dist/asl-repeater-manager_<ver>-1.deb12_all.deb
./deploy/build-deb.sh trixie       # Debian 13 only → dist/asl-repeater-manager_<ver>-1.deb13_all.deb
```

The `.deb` files land in `dist/`. The build runs the test suite first, through `tests/run.sh`. It refuses to start when `debian/changelog` and `asl_rm/__init__.py` hold different versions. It builds the package as `<ver>-1.deb12` or `<ver>-1.deb13`, so the file's name says which Debian it is for.

## Releasing

1. Write the version and the changelog entry. The entry becomes the release notes, so write it for node owners:

   ```bash
   tools/release.sh 1.0.1 < notes.txt   # bullets: "* text" or "- text", wrapped lines indented
   tools/release.sh 1.0.1               # or type them in $EDITOR
   ```

2. Commit both files as `Release 1.0.1` and push to `main`.
3. Push the tag: `git tag v1.0.1 && git push github v1.0.1`. The Release workflow tests and builds on Debian 12 and 13, then attaches both `.deb` files to a new GitHub release. It stops if the tag and the changelog disagree.

To try the workflow without publishing, run it by hand from the repo's **Actions** tab: it tests and builds, and leaves the packages with the run.

`tools/release.sh` sets `__version__` and adds the entry on top of `debian/changelog`, with the previous entry's name and today's date. It refuses a version that isn't three plain numbers or isn't above the current one, and an entry that is empty, doesn't start with a bullet or has an empty bullet. Then neither file changes.

## Layout

- `asl_rm/` the Python service: AMI, snapshots, stats cache, auth, history, admin, sounds, system info, DVSwitch, schedule, action log, settings backup, themes, connection history (`sessions.py`), the Stats page (`statspage.py`), the activity log import (`archive.py`), scheduled links (`scheduled_links.py`, `scheduled_links_runner.py`, which carries them out, `end_wait.py`, which decides when one may end, `link_alerts.py`, the words of its alerts, `link_alert_player.py`, which plays them, `turns.py`, whose turn it is on a repeater when a scheduled message is due there too, and `gate_speaker.py`, which has an AMI gate play them on a repeater elsewhere (`gate_announce.py` has it speak what someone announces there, and `gate_messages.py` the scheduled messages), and `link_ends.py`, when one ends as pages show it), saved messages (`messages.py`, `wording.py`, which fills in a node's club name and callsign, and `message_audio.py`, which keeps the speech made for each node) and what is scheduled of them (`message_schedule.py`)
- `gate/` [`allstar-ami-gate`](../gate/README.md), a program of its own that runs on a node: one file, standard library only, with its own config, unit, tests, glossary and ADRs. It isn't in the `.deb` ([ADR 0011](adr/0011-the-ami-gate-lives-here-as-its-own-program.md))
- `web/` the dashboard (plain HTML, CSS, and JavaScript, with no build step)
- `config/` demo config and examples
- `debian/` Debian packaging
- `deploy/` package build script, config generator, Apache snippet, root helper, node status updater
- `docs/` the documentation pages linked from the README
- `tools/` development helpers: `demo.sh` for throwaway demos, `map-check.sh` for the network map's drawing, `page-diff.sh` for what a change did to the page, `web-sdr-check.sh` for the Web SDR dock, `openwebrx.sh` for a real Web SDR to try things on, `release.sh` for a release's version and changelog entry
- `data/` SQLite users and login sessions, last heard, daily totals, connection history, the action log, scheduled actions, scheduled links, saved messages, and the node directory cache for the demo
- `images/` screenshots for the README

Node snapshots, last heard, and the favorites scan arrive on `/ws`. Commands are `POST /api/command` and stay off the socket.
