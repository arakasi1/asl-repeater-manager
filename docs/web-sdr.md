# Web SDR

A Web SDR is a receiver on the internet that people listen to in a browser. You can name one here, your own or someone else's, as long as it runs OpenWebRX or OpenWebRX+, 1.2.0 or later. The dashboard then shows its live waterfall, with your repeaters marked on it, and one click plays what is heard on a frequency over the air.

It takes [one setting](#setting-it-up). The first half of this page is what people see and hear. From that setting on, it is for whoever runs the site.

## The dock

On a desktop or tablet, the **Web SDR dock** opens by itself along the bottom of the dashboard:

- **The name and the band:** the band's name as the Web SDR gives it, beside the range it really shows. Both follow when somebody changes the band there.
- **A Web SDR with several radios** has a switch for them beside the band. It moves only you, never anyone else there, and your browser remembers it. A radio is called what the names of its bands start with. If one stops working and the Web SDR moves you to another, the dock follows and says so. It also says when the one you picked doesn't come within 5 seconds, and you stay where you are.
- **Your repeaters** at their frequencies, each a button that [listens](#listening) with a line down to its signal. Two on one frequency share one. Any outside the band are listed after **Not in this band**. Every node with a [`frequency`](configuration.md#node-roles-labels-and-operators) counts, partners' included.
- **Your bookmarks,** other frequencies that an admin [chose to name](#bookmarks), in a quieter row below the repeaters. A mode other than FM stands beside the name. One without room for its name is a small line, and the mouse shows its name, frequency and mode. One in a mode that the Web SDR lacks, or that the dashboard [can't play](#another-mode), is dimmed, and says so under the mouse. On a repeater's frequency only the repeater shows.
- **The waterfall:** the newest line is on top, and the stronger a signal the brighter it is. The background noise is always the same blue, whatever lowest level the Web SDR's owner has set for its own page; the highest level is the owner's.
- **Taller** makes it just over half the window, and **Hide** leaves a small **▴ Web SDR** tab at the bottom left. Each browser remembers both. Where the system asks for reduced motion it starts hidden.
- **Web SDR's page ↗**, for people who are logged in, opens the Web SDR's own page in a new tab, for what the dashboard leaves out.

It is connected only while it is open, and takes one of the Web SDR's places for that time. Hiding it disconnects at once, and so does a login that ends where [it takes one](#who-gets-the-address) to have the Web SDR. A dock that nobody uses [lets go by itself](#when-the-dock-lets-go).

The dashboard never changes the band, which would change it for everyone else there. The dock isn't on the Admin, History and Stats pages or the pop-out map, and a phone has [a page of its own](#on-a-phone) instead.

## On a phone

A window up to 640 px wide or up to 480 px high counts as a phone, a small window on a computer too. Tablets get the dock. In place of the dock there is a **Web SDR** link above the map, or above the list where the map is off. Nothing connects, and no data is used, until someone taps it. It opens a full page, where all that follows below works as in the dock. What is different:

- **The band runs down the side,** from the lowest frequency on top to the highest, with the newest line of the waterfall at the left. The scale beside it has your repeaters' frequencies at their places, and a small line for each bookmark.
- **The list beside it** has the repeaters first and then the bookmarks, each to tap and hear. One that can't be played is dimmed and says why, and repeaters outside the band are named at the end.
- **A tap on the waterfall** listens there, and moving a finger along it does nothing. A phone shows several kHz in each pixel, so for a frequency that has to be exact, [name it](#bookmarks).
- **There is no volume slider,** since a phone has buttons for that.
- **Leaving it ends everything at once,** sound included: **← Dashboard**, the phone's own Back, or closing the tab. So does a window that grows to a tablet's size, such as a phone that unfolds, which then gets the dock. Turning the phone changes only the layout, and the sound goes on.
- **Many phones stop the sound when they are locked,** or when you go to another app. That is the phone's doing. Back within a minute it goes on by itself where the phone allows that, and after that **Listen** brings it back.

Its address is `/?view=web-sdr`, so it can be a phone's own bookmark. In a larger window that address opens the dashboard with its dock.

## Listening

- **Click a repeater, a bookmark, or anywhere on the waterfall,** to hear what is on that frequency over the air, whether or not the repeater is linked. The frequency and the mode show under the mouse first. A click a few pixels from a repeater or a bookmark means that one, and anywhere else the nearest 5 kHz. A bookmark plays in its own mode, and everything else in FM, until you pick [another mode](#another-mode).
- **With a finger, on a tablet,** move it along the waterfall to see the frequencies, and lift it to listen. Lifted above or below the waterfall it changes nothing.
- **By keyboard,** the repeaters are buttons. The bookmarks come next, all together: left and right go from one to the next, **Home** and **End** to the first and the last, and Enter listens. The waterfall is last. There, left and right move a marker by 5 kHz and stop at each repeater and bookmark on the way, and Enter listens.
- **Stop** ends the sound and keeps the waterfall and the frequency. **Listen** brings it back.
- **The volume** is beside it. At zero it counts as not listening. Your browser remembers the last volume that could be heard, and nothing else about listening: not the frequency, nor that you were listening.
- **It never plays by itself.** Sound comes only after a click or Enter, and only on the connection it was asked for. After a break, a pause, a lost connection or a reload the waterfall comes back alone.
- **Nobody is cut off while they listen,** however long the net takes and whether or not the tab shows: the dock [lets go](#when-the-dock-lets-go) only when it is just watching. A Web SDR that is full, or a connection that is lost, does end it.
- **When somebody changes the band** and your frequency is still in it, the sound carries on after a short gap. Otherwise it stops and the dock says why: "Audio stopped: the radio moved to 70 cm." Switching to another radio stops it too.
- **"Your browser stopped the sound"** shows when your browser won't play, such as after it paused the page. If you come back to the page within a minute and it is still connected, the sound goes on by itself where the browser allows that. After that, press **Listen**.
- **What you hear is a little behind,** about half a second, so that a slow network leaves no gaps. Where messages keep coming late it waits up to a second.
- **Where nobody talks it is silent:** the [squelch](#the-squelch) sets itself. When somebody stops talking, up to half a second of hiss can follow, as on a radio.
- **The alerts' chime** plays as before, over it.
- **It works on a dashboard over plain HTTP too,** as long as the Web SDR can be [reached from there](#check-it-from-your-browser).

### The squelch

- **Auto** is on from the start. It puts the squelch 10 dB above the noise beside your frequency: up to 100 kHz to each side, averaged over the last 3 seconds, going by the quietest quarter of it. The frequency itself is left out, so somebody who talks there isn't shut out, and busy neighbors don't count either. It follows when the noise changes, such as after someone turns the Web SDR's gain.
- **It begins with silence, never with hiss.** For the first third of a second after a band is shown, before the noise is known, the squelch is closed. Someone who is already talking is heard as soon as the Web SDR has measured them, within about half a second.
- **The slider** sets it by hand. The bar behind it is the signal on your frequency, in a stronger color while it gets through, so for a weak station put the slider just below where the bar reaches when it talks. All the way to the left it is open and lets everything through.
- **By hand it stays** for the next frequencies too, until you press **Auto**, the band changes or the page closes, a phone's page too. Hiding the dock doesn't change it. Your browser remembers nothing about it.
- **What Auto can't know:** interference on the frequency itself isn't in the noise beside it, so it can come through, and a station less than 10 dB above the noise stays shut out. The slider is for both.
- The digital modes have no squelch, so there it is gone, and [who talks](#who-talks-on-a-digital-frequency) has its place.

### Another mode

The menu beside what is playing has FM, AM, USB, LSB, CW, DMR, YSF, D-STAR, NXDN, P25 and M17, less any that the Web SDR says it doesn't have. It is for the frequency you are on: the next click plays a bookmark in its own mode, and anything else in FM. That is how to hear the digital side of a repeater that has both. In a digital mode you hear only calls in that mode. Picked while nothing plays, it is for the next **Listen**.

Sound that a Web SDR sends at a higher rate or in stereo can't be played here: WFM, broadcast FM, DRM, DAB, HD Radio and IQ. Use the Web SDR's own page for those.

CW is tuned as on the Web SDR's own page, 800 Hz below the signal.

### Who talks on a digital frequency

While you listen in DMR, YSF, D-STAR, NXDN, P25 or M17, the dock and a phone's page show what the Web SDR says of the call: the callsign and name, the talkgroup (**TG**) or the station called, DMR's slot, and the repeater it came in through (**via**). In DMR both slots can be in use at once, and each has a line of its own. What the Web SDR doesn't say is left out, and so is "everyone" as the station called.

- **A number in place of a callsign** (**ID**) is all that a DMR, NXDN or P25 radio has to send. The callsign comes from the text that many DMR radios send about a second later, or from the Web SDR, if its owner has it look up IDs.
- **It goes when the call ends,** and at once when you stop, pick another frequency or mode, or the band or the radio changes. If the Web SDR never says that a call has ended, it goes once you have heard nothing for 5 seconds. A call that the Web SDR can't play, such as an encrypted one, goes then too.
- **Locations are never shown.** The fields for them are left alone, and coordinates and grid locators in a talker's text are taken out. A place written as a name, like a town's, can't be told from any other word. Everything else is shown as it was sent, in one short line: the mouse shows all of one that is cut off.
- **Nothing is kept.** The calls aren't stored or logged, and don't count for Last heard. They go from the Web SDR to your browser, never through the dashboard.
- **A screen reader** says who talks about two seconds into a call, once the name is known, and at most every 10 seconds.
- **Tried with:** DMR and M17, on a real OpenWebRX+. For the other four, the dashboard goes by how OpenWebRX+ names the fields, and nobody has tried them yet.

## When the dock lets go

The Web SDR has other users, and often a schedule of its own. So a dock that is only watching doesn't hold its place all day. Listening means that someone clicked to listen, hasn't stopped or muted it, and their browser lets it play; a silent channel still counts. None of this is for them. These times are fixed:

| When | What it does |
| --- | --- |
| Its tab has been hidden for 1 minute | Disconnects, and is back a few seconds after the tab shows |
| Nobody has clicked, pressed a key or moved the mouse on the page for 4 hours | Pauses, until someone presses **Resume** |
| 5 minutes past each hour | Disconnects together with every other dock on your site. 20 seconds later they begin to come back, each at its own moment within a minute, and count down to it |
| Fewer than a quarter of the Web SDR's places are free, or none where it has fewer than four | Docks leave one by one, at random moments, until the quarter is free. Each that left looks again about every 5 minutes, and stays only if it takes none of that quarter |

- **The hourly break** is there because OpenWebRX brings a radio back to its scheduled band only once nobody has been connected to it for 10 seconds, and holds back a scheduled change for as long as anyone is. It goes by the dashboard's clock, whatever a viewer's own computer says, so keep that one right. In a time zone that is half an hour off, it comes at 35 past. It can't help while someone else is connected, such as a visitor on the Web SDR's own page or another site's dashboard.
- **A page opened during the break**, or **Try now** pressed in it, waits for its end. A click to listen doesn't: it connects at once, also from a pause and from a Web SDR that is busy.
- **The quarter** counts everyone on the Web SDR, by the numbers it sends itself. On one with 20 places, docks leave 5 free for its own visitors.

## When there is nothing to show

The last picture stays, dimmed, and the dock or the phone's page says why:

| It says | What that means | What it does |
| --- | --- | --- |
| The Web SDR is busy. Click a repeater to listen. | It [left to make room](#when-the-dock-lets-go). A click on a repeater, a bookmark or the waterfall connects again and listens | Looks again about every 5 minutes |
| The Web SDR is full. | All its places are taken, or all that one address may have | Tries again about once a minute |
| The Web SDR isn't accepting connections from your address right now. | It has banned your address, most likely for [too many connections at once](#several-dashboards-at-one-address) | Nothing, until you press **Try now** |
| The Web SDR has no radio available right now. | It answers, but none of its radios works | Stays connected, and carries on when one returns |
| The Web SDR isn't sending a picture. | Nothing came for 15 seconds, nor after connecting once more. Sound that someone listens to counts too | Tries again about once a minute |
| The Web SDR can't be reached. | Anything else: nothing answers, the connection was lost, or it is older than 1.2.0 | Tries again about once a minute |

**Try now** tries at once. However often it is pressed, one page's connections are at least 2 seconds apart, so that no amount of clicking gets an address [banned](#several-dashboards-at-one-address); until then it says "Connecting…". Where the Web SDR can't be reached, admins also get **Check the setup**, which opens [the Admin page's tab](#check-it-from-your-browser). The dashboard tries by itself only in a tab that you can see, and at random moments, so that many dashboards at one address don't all come back together. An address that is banned while it is connected isn't told: the dock then says at first that the Web SDR can't be reached, and learns the reason on its next try.

## Setting it up

In `asl-rm.ini`, then restart the dashboard:

```ini
[web_sdr]
url = https://sdr.example
```

**Ask the owner first if it isn't yours.** Every open dock takes one of its places, and [what its viewers and its owner get to see](#what-viewers-and-the-owner-see) is worth telling your visitors too.

| Key | Values | Meaning |
| --- | --- | --- |
| `url` | `http://` or `https://`, a host, and if needed a port and a path, e.g. `http://sdr.example:8073/radio` | The Web SDR's address. Anything from a `?` or `#` on is dropped. Without it the feature is off. `demo` is the [made-up Web SDR](development.md#the-made-up-web-sdr) of demo mode, and works only there |
| `name` | text | What to call it, in place of the name it gives itself |
| `access` | `everyone` (default) or `login` | Who gets it: everyone who may watch the network, or only people who are logged in. Anything else counts as `login`, with a warning |

### Who gets the address

The server decides, for the address, the name, the bookmarks and everything else about it at once:

| | Not logged in: `public = none` | `read` or `limited` | Logged in, any role |
|---|---|---|---|
| `access = everyone` | ✗ | ✓ | ✓ |
| `access = login` | ✗ | ✗ | ✓ |

- **The page's security policy** keeps a browser from connecting anywhere but the dashboard. It opens for this one address, scheme and port included, and only for people who may have it. After logging in, the page has to load again for that.
- **`login` hides the address on the dashboard only.** It doesn't protect the Web SDR, which anyone who knows its address can still open.
- **With `everyone`**, any visitor's browser can read the address.

### What viewers and the owner see

Each viewer's browser connects to the Web SDR by itself, never through the dashboard.

- **The owner sees the address of everyone who is connected.** On a desktop that takes no click: the dock opens with the dashboard, so looking at the dashboard is enough. On a phone it takes opening the Web SDR's page.
- **Viewers can read everything that it sends,** whether or not the dashboard shows it. That includes its address, and the exact coordinates of the receiver, as its owner has set them. If it is yours and stands at your home, set coordinates that you don't mind everyone knowing.
- **The dashboard keeps none of it:** no record of who watched or listened, nor to what.

### Check it from your browser

On the Admin page's **Web SDR** tab, **Check** connects to the Web SDR from your own browser, as a viewer's would, says what it found, and disconnects as soon as it knows. That takes a second or two if it works, and up to half a minute if something doesn't answer. It never runs by itself, and the dashboard's server never connects.

| It says | What to do |
| --- | --- |
| It works from this browser, with its name, version, band and places taken (your check is one of them) | Nothing |
| This page is HTTPS, so browsers won't connect to a plain HTTP Web SDR | Give the Web SDR an HTTPS address, for example with a proxy in front of it. This shows without pressing **Check**, which wouldn't find anything else |
| The Web SDR is full, or isn't accepting connections from your address | Nothing: it is set up right. A ban is for your address, and [ends by itself](#several-dashboards-at-one-address) |
| This Web SDR runs an older version | Its owner has to update it to 1.2.0 or later |
| It has no radio available right now, or sent nothing after greeting | The address is right. Its owner has to look at the radio, or try again in a few minutes |
| Something answers here, but not as an OpenWebRX Web SDR | Look at the address: another program is there |
| A web server answers here, but it didn't accept the connection | Look at the path, and whether a proxy in front of the Web SDR passes WebSockets. A server that sends browsers on to another address ends up here too: use that address |
| Nothing answered | Look at the address, the port and the certificate, and whether it is running. A browser doesn't tell a page which of these it is. A web server that forbids other sites to use its answers (`Cross-Origin-Resource-Policy`) looks the same |

- **A private address:** if it works, **Check** adds that only people on that network can reach it. It goes by the address as written and looks no name up. Private are `10.…`, `172.16.…` to `172.31.…`, `192.168.…`, `127.…`, `169.254.…`, and `100.64.…` to `100.127.…` (Tailscale and other shared ranges), names without a dot, such as `localhost`, and names that end in `.local`, `.localhost`, `.lan`, `.internal` or `.home.arpa`. Any other name counts as public, even if it leads to a private address.
- **"From this browser"** is all it can say. Someone elsewhere can be kept out by a firewall, or by a ban on their own address.
- **Pressing it again and again** is safe: its connections are at least 2 seconds apart, one at a time, so they don't get you [banned](#several-dashboards-at-one-address).
- **Leaving the tab** ends a check that is running.

### When something is wrong

A mistake never stops the dashboard from starting. It is logged as a warning, and admins read it on the Admin page's **Web SDR** tab, which is there whenever `url` has anything in it. Nobody else is told.

- **A bad address** turns the Web SDR off. That is one with no `http://` or `https://`, no host, an impossible port, characters that don't belong in an address, or a username or password in it. What you typed isn't repeated, in case it holds a password.
- **An IPv6 address** by its number is a bad one too, since browsers don't let a page connect to it. Use a host name. Write a host with letters beyond a to z in its `xn--` form.
- **A `frequency` with no number in MHz**: a node is placed on the Web SDR by the first decimal number in its [`frequency`](configuration.md#node-roles-labels-and-operators), such as the 146.940 of "146.940 MHz". Write a whole number with its decimals, `147.000`. A node with a `frequency` that has none gets no place.

## Bookmarks

On the Admin page's **Web SDR** tab, admins keep the list of other frequencies to name in the dock, such as simplex channels and another area's repeaters. Each has:

| | |
| --- | --- |
| **Name** | 1 to 40 characters, on one line |
| **Frequency** | In MHz, such as `146.520`, with up to 6 decimals (to the Hz). Above 0 and below 1,000,000 MHz, which is as far as the dock can show a Web SDR's band |
| **Mode** | FM, AM, USB, LSB, CW, DMR, YSF, D-STAR, NXDN, P25 or M17 |

- **One for each frequency,** and at most 200.
- **Each change saves at once.** Dashboards that are open get it when they next load.
- **Two admins at once:** if another admin changed a bookmark since you last saw it, your change or deletion isn't made. You see what it is now, and can save or delete again.
- **"Not shown: Ridge Hill is on this frequency"** under a name means that one of your repeaters is on the same channel, where the dock shows only the repeater. Less than 1 kHz apart counts as the same: a repeater's `frequency` is often written with three decimals, such as 446.006 for 446.00625.
- **With a bad address** the list works all the same, so it can be ready before the Web SDR is.
- **The Web SDR has bookmarks of its own,** which you can [copy](#copy-the-web-sdrs-own-bookmarks) instead of typing them.
- **Who sees them:** whoever [gets the address](#who-gets-the-address). The list to edit goes to admins only.
- **They are in the [settings backup](backup.md),** with the users. Each change is in the [action log](action-log.md), for admins only.

### Copy the Web SDR's own bookmarks

**Copy from the Web SDR…**, beside **Add bookmark**, fills the list from what the Web SDR's owner has named. It connects from your own browser, as **Check** does, reads the bookmarks of the band that is shown at that moment, and disconnects. Then it names the band and shows a checklist. Nothing is ticked to begin with, and nothing in your list changes that you didn't tick.

- **Several radios:** it asks first which one's bookmarks you want, and connects once more for them.
- **Another band:** only the band that is shown can be read, since the dashboard never changes it. Come back when the Web SDR shows the other one.
- **New:** tick them one by one, or press **Select all new**. Where more are new than your list has room for, that ticks as many as fit, lowest frequency first.
- **Different in the list:** yours has another name or mode on that frequency. Both are shown, and a tick takes the Web SDR's.
- **Two on one frequency:** only one can be ticked, and ticking the other takes its place. **Select all new** takes the first.
- **Only counted:** those in your list already, those on your repeaters' frequencies (less than 1 kHz away), those in a mode that can't be heard here, those there twice, and those that can't be used: without a name, with no frequency in the band, or in a mode that the Web SDR says nothing of.
- **A long name** is cut to 40 characters, and the checklist says so.
- **The 200:** the line above the button always says how many more fit. With too many ticked it says how many to untick, and the button waits.

| Its mode there | Becomes |
| --- | --- |
| One of the 11 above | The same |
| A text mode, such as packet or FT8 | The mode it rides on, as the Web SDR says: FM for packet, USB for FT8. You hear the tones, and no text shows |
| One without sound, such as ADS-B, or whose sound [can't be played here](#another-mode), such as WFM | Left out |
| Another with sound, such as TETRA | Kept as it is |

The copy is taken as a whole or not at all. If another admin changed one of the same bookmarks in the meantime, or filled the list, nothing is copied: the checklist then shows the list as it is now, without the ticks that no longer fit it, and says why. What they changed elsewhere in the list stays.

If it doesn't work, it says so [in the same words as **Check**](#check-it-from-your-browser), or that the Web SDR didn't send its bookmarks. Its connections and those of **Check** are at least 2 seconds apart, so pressing both is safe. With a bad address, or a plain HTTP one on an HTTPS page, it is off. A copy is one entry in the action log.

## The Web SDR's limits and bans

These are the Web SDR's own, and the dashboard can only keep its pages within them. If it is yours, look at them before many people use the dock. If it isn't, they are its owner's to decide.

- **Its places:** how many may be connected at once (`max_clients`), 20 unless it was changed. Every open dock and every phone with the page open takes one, and docks that only watch [keep a quarter free](#when-the-dock-lets-go) for its other visitors.
- **Places for one address** (`max_clients_per_ip`, in OpenWebRX+ since 1.2.87), also 20 unless it was changed. Everyone in one building shares an address, such as at a club's meeting.
- **A proxy or tunnel in front of it** has to pass on each visitor's real address, in `X-Forwarded-For`. Otherwise the Web SDR takes all of them for one: they share the places of one address, and a ban shuts everyone out.

### Several dashboards at one address

OpenWebRX+ takes many connections at almost the same moment for a robot. About five from one address within a few seconds ban that address for 12 hours. A browser that restores a window full of dashboard tabs can do that, and so can several people in one building who open the dashboard together. Connections 2 seconds or more apart are safe.

One page never comes near that, however often someone clicks: its own connections are at least 2 seconds apart.

The Web SDR's owner can turn this off in its general settings: **Detect and ban bots trying to connect** (`bot_ban_enabled`), which is on by default. It is on or off only, and turning it off also stops it from banning people who keep switching its bands.
