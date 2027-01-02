# Glossary

Terms for the network view (issue #25). The DARC network is the first it models, but the terms are general (ADR 0003).

**Hub**
: A node that others join, often with no radio of its own. On the DARC network: the club hub (603210), Event 1 (603214) and Event 2 (603215), which the club calls *rooms*; the page shows each hub's label, so managers never see the word. Set with `role = hub` in `nodes.ini`.

**Repeater**
: A node with a radio that joins hubs and isn't connected to directly by outsiders: Webb Hill, Utah Hill, Toquerville, and ZDL's 572781. Set with `role = repeater`. Which hub it's in is never configured; it's read from its live links.

**Standalone repeater**
: A repeater that is in none of our hubs right now. It may still be linked to an outside node. Read from its live links, like the hub a repeater is in.

**Bridge**
: A node with no radio that carries one digital-mode talkgroup (DMR, say, through DVSwitch) into one of our hubs, so the analog repeaters in that hub hear it. It sits in that one hub and leaves it while the hub, or a hub joined to it, has a Linked session: an outside node it dialed. It returns when that link ends. Someone can choose to have it **Kept in** for one such link instead. Its hub is whichever of our hubs it dials: it can be moved to another, a partner's included, with **Link to** on the bridge or on that hub, or for a while with a Scheduled link. It is never linked to an outside node itself. It can carry an operator tag like a hub or repeater. Not DVSwitch itself, which is the software behind it.
_Avoid_: gateway, digital node

**Kept in** (a bridge)
: A bridge that stays in its hub, or joins one, while that hub or a hub joined to it has a Linked session, because someone chose it for that outside link. The digital side is then heard on the outside node. The choice belongs to that one link and ends with it: any other outside link nobody chose it for still takes the bridge out. Chosen in a hub's Scheduled link, it also covers a bridge that comes in on a schedule while that one is in progress. Chosen in the bridge's own Scheduled link, it covers that link's window instead.
_Avoid_: pinned, locked

**Digital talker**
: Whoever is talking on a bridge's digital side: a callsign, or an ID where the bridge knows no callsign for it, with the mode they came by ("N0CALL via DMR"). It comes from the bridge's MMDVM_Bridge log, never from AllStar, which hears only the bridge's own node, and is set on that node's key-up, the origin. Not a node: it can't be linked to, dialed or allowed.

**Joined hubs**
: Two or more of our hubs linked to each other, directly or through another of them, so that they carry the same audio. Each is still a hub of its own, with its own repeaters, links and counts.

**Open hub**
: One of our hubs that takes any node that dials in, as long as it comes alone: a Visitor or Member with more nodes behind it than the hub allows (`max_behind`), or that makes a loop, is dropped, unless the hub lists it as exempt (`behind_exempt`). Its allowlist, if any, is a separate matter: with one on, it is its Members that are watched.

**Behind** (a link)
: The nodes a hub reaches only through one link, not counting the far end itself. Private node numbers and nodes registered to the far end's own callsign don't count. Not the "N linked" figure on a node card, which is every node reached through all its links together. Where it can't be told which link brought some nodes, no link has them behind it: the rows say so instead.

**Loop**
: One of our nodes behind a Visitor or Member link, or a Visitor or Member linked straight to two of our nodes at once, joined hubs or not. Audio then reaches our network twice.

**Operator** (of a repeater or hub)
: The group that owns a third-party node, such as ZDL. Set with `operator =` on a hub or repeater; shown as a tag. Not to be confused with ASL Repeater Manager's *operator* login role.

**Site tag**
: A short tag for the site's own hubs and repeaters (those with a role and no operator tag), set with `site_tag =` in `[site]` and shown where a partner's operator tag would be. Display only: a node with it is still Club and never a partner.

**Partner**
: A group with an operator tag on its nodes. It joins the club hub through its own hub, which its repeater sits in (ADR 0004). A session whose far end is any of its nodes is class Partner.

**Partner hub**
: A hub with an operator tag: the partner's own hub, which its repeater sits in. It joins a club hub through a link between the two hubs, and is linked elsewhere like a repeater (ADR 0004).

**Member**
: Someone on a club hub's allowlist (a hub without an operator tag). A Member is a Member on any node, the partner's included, unless a hub or repeater dialed it (then it's Linked); a partner's allowlist makes no Members.

**Transmission**
: One keying as heard across the network: an origin plus its echoes. Either a key-up or a kerchunk. Last heard shows one row per transmission.

**Origin**
: Where a transmission started: a repeater's local RF receiver ("Webb Hill RF"), or a link from a node the dashboard doesn't watch (an outside node or app user).

**Echo**
: A transmission on a watched node whose source is another watched node: the same audio relayed. Echoes are stored but never shown as their own row.

**Key-up**
: A real transmission: one that isn't a kerchunk. On a repeater, a user keying its receiver on RF; on a hub, every transmission it heard directly, an outside talker's included. IDs, telemetry and network audio are not key-ups. On repeaters ASL Repeater Manager times each transmission from app_rpt's key events (an RX 1 and then 0), however short; only while a repeater's event session is down, turned off (`key_events = no`) or not receiving does it fall back to polls, which can miss ones shorter than a poll. On nodes without `role = repeater` they come from polls. The page shows key-ups and kerchunks side by side ("37 key-ups · 10 kerchunks"), never one count holding both.
_Avoid_: over

**TX key-up**
: The transmitter keying, for any reason: local repeat, link audio, IDs, telemetry. app_rpt's `KeyupsToday` counts these, so ASL Repeater Manager doesn't show it as key-ups.

**Favorite**
: A node on the site's shared watch list, kept in a favorites file and grouped under Headings. The list is for watching other nodes' activity. On a site with node roles, linking happens on the hub cards and repeater tiles, where favorites are offered as targets, never from the list itself. Not a link, and not tied to one user.

**Heading**
: A favorites entry with no node: a group title, or a command that isn't a link. It sits where the file puts it and is never linked to.

**Keyed**
: In the favorites table, how long ago a node's own receiver last keyed, as the node reports it to AllStarLink's stats. It covers whatever receiver the node has (a repeater's RF, a hotspot's radio, or software on that channel, such as a parrot or a bridge), never audio arriving over links, so a hub with no radio, or a node nobody has keyed since app_rpt last started, has no Keyed time. Not a Key-up: we don't watch these nodes, so we can't say it was a user on RF.

**Talker's line**
: On the map, the line from whoever is talking (a repeater, a linked node or an app user) to the hub that hears them. It shows only while they talk, and never shares a line with audio going the other way. The line between two joined hubs is a talker's line too: it carries the talker's audio from the hub that hears them to the other, both ways with a talker on each side, and it is there at rest, thin and gray.
_Avoid_: way in, bus, stub

**Listeners' line**
: On the map, the line from a hub out to a repeater or to a group of linked nodes or app users that gets the hub's audio. It is lit only while someone there gets that audio.
_Avoid_: bus, lane, way out

**Kerchunk**
: A transmission on a repeater's receiver shorter than the kerchunk threshold (1.5 s by default): someone checking the repeater is up. Counted and tagged, never a key-up, and ignored when QSOs and unanswered key-ups are worked out. Not app_rpt's "kerchunks" (`KerchunksToday`), which counts local transmissions of any length that reach a courtesy tone.

**QSO**
: A stretch of at least two key-ups on a hub with at least `qso_quiet_seconds` (5 minutes by default) of quiet on either side; kerchunks neither extend it nor break the quiet. Counted per hub, on the day it started, with its length kept. A repeater took part in a QSO when one of its key-ups is in it. On RF nobody can tell who talked, so a QSO says that a conversation happened, not who was in it.
_Avoid_: long QSO (a long one is just a QSO; a planned one is a Net)

**Unanswered key-up**
: A key-up with no other key-up on the same hub within `qso_quiet_seconds` before or after it; kerchunks don't answer it. Judged across the whole hub, so a reply on another repeater in that hub answers it; a repeater in no hub is judged on its own. Whatever its length. The Stats page calls it "No reply"; hub cards and repeater tiles say "unanswered".

**Moment**
: When one unanswered key-up or kerchunk happened, kept so the Stats page can mark it on a hub's timeline: its time, the hub it counts on (none for a repeater in no hub), the node it came from, and whether it was a no-reply or a kerchunk. An unanswered key-up's moment is taken back with its count when an answer comes. The page calls them marks.

**Message**
: Something ready to be said in Announce: a sound with a title, and for a typed one the wording and voice its audio was made from. A recording is a message without wording, and one with blanks has no audio until they are filled in. It keeps its name in the sounds library through every edit, so whatever is set to play it goes on working. Only on sites with node roles.
_Avoid_: announcement (what is heard when one plays; `announcements/` is the folder)

**Message template**
: The text a new message starts with in Announce, usually an opener and a closer. It is a setting, for the site or for one node. It goes into the text box as plain text, with that node's club name and callsign filled in, and a saved message has no tie to it.

**Blank**
: A name in braces in a message's wording, such as `{event}`. `{club}` and `{callsign}` are filled in from the settings of the node it plays on, and every other by whoever plays or schedules the message. In a scheduled link's alert nobody can be asked, so besides `{club}` and `{callsign}` only `{name}`, `{start}`, `{node}` and `{target}` work, which the link fills in. The message keeps its blanks, and a scheduled one keeps what was filled in for it. Nothing plays with a blank left empty.
_Avoid_: placeholder, variable, template (a Message template is what a new message starts with)

**Finished wording**
: What a message or an alert says on one node: its wording with every blank filled in. It is what the preview shows, the length limit counts and the voice speaks. Only the voice gets QST and callsigns letter by letter, and a gate's own limit counts them that way.

**Scheduled message**
: A message set to play at one or more times, on a hub and on to its links, or on one repeater's own radio and nowhere else: once on a date, every week on chosen days, or every month on a weekday such as the 3rd Wednesday or on a date, perhaps some days before it and perhaps until a last date. It belongs to its message: it plays whatever wording the message has by then, and goes when the message is deleted. Any operator who may control that hub or repeater keeps it, whoever added it. It is also one of the actions in Admin's Schedule tab, where admins keep every kind.
_Avoid_: scheduled announcement, scheduled sound (a sound in the schedule that isn't a message, or that goes to a repeater's links, is an admin's)

**Scheduled link**
: A named window (days, a start and an end) during which one node is linked somewhere and then put back: one of our hubs to an outside node or to another of our hubs, a repeater or partner hub into one of our hubs (or to an outside node), or a bridge into one of our hubs. At the start it drops every link the node dialed out; at the end, after a pause in traffic from either side of the link, it drops the scheduled link and restores what it dropped. It says so on the air with **alerts**: warnings and a confirmation, on a repeater's own RF or to a hub's links, which an outside node a hub dialed never hears. A bridge's has no alerts. Someone can **end it early** with End now: the same end, at once instead of after a pause, for that one window only. Someone can also **change its end** while it is in progress, to a sooner or later time, again for that one window only; the pause is then waited for from the new time. Its figures are what was heard in its window.
_Avoid_: net, event (a Net is what people use scheduled links for; Event 1 and 2 are hubs)

**Net**
: Plain English: a planned on-air gathering, set up with scheduled links. Never detected from traffic: a long conversation nobody scheduled is a QSO.

**Visitor**
: The session class for everyone who dialed in and is not Club, Partner or Member (see Class). Elsewhere the docs also say "visitors" for people browsing the page without logging in; that is about logins, not a session class.

**Session**
: One link from connect to disconnect, with its IP, ISP, class, key-ups and talk time.

**Action**
: Something a person or the dashboard itself did, or tried to do: a link made or dropped by hand, a scheduled link starting, a login, a changed setting. It has who, when and a result (done, refused or failed). Not a Session, which is what a link did, whoever caused it: one Link to is an action, and the link it makes is a session, while a Visitor who dials in makes a session and no action.
_Avoid_: event, log entry

**History**
: The record of what happened, in two lists: Connections, which holds sessions, and the Action log, which holds actions. Not Stats, which counts and compares.

**Settings**
: What a person chooses for their own browser: theme, display, alerts, which nodes to follow. Nobody else sees a difference.
_Avoid_: preferences

**Site settings**
: What an admin chooses for everyone, such as the default theme and the logo.
_Avoid_: settings, alone, for these

**Class**
: Who is at the far end of a link, decided when it opens by the direction rule and kept until it drops: Club (our own nodes), Partner (a node with an operator tag, hub or repeater), Linked (an outside node a hub or repeater dialed), Member (in a club hub's allowlist; read only with connection history on), Visitor (everyone else). Sessions, hub rows and Last heard all carry it.

**Direction rule**
: How a link's class follows from its far end and which end dialed it (app_rpt's `OUT` or `IN`), in order: Partner if the far end has an operator tag; Club if it's one of our nodes; Linked if a hub or repeater dialed it out; Member if it's on a club hub's allowlist; else Visitor. Our own nodes and a partner's stay Club and Partner whichever end dialed; only a hub's or repeater's outgoing links are Linked.

**Linked**
: The class of an outside node a hub or repeater dialed out to: another club's net or another site's node it is visiting, as opposed to someone who called in. A member's node it dialed is Linked too. Not the "N linked" count on a node card, which is every node reachable through its links.

**Link to**
: One of our nodes dialing a hub or an outside node, replacing every link it had dialed out: connect the new one, confirm it, then drop the old ones. Links dialed into it stay. It is the same for a repeater, a partner hub and a club hub; a repeater or partner hub sits in at most one of our hubs, so its hub link is replaced whichever end dialed it, and loops between our hubs are refused. A bridge's Link to offers only our hubs. The person is asked first every time, and the question names any link it would replace. Where a hub's link would take a bridge out, the question also offers to have it Kept in; where a bridge would join a hub that links out, it warns of that. A scheduled link starts the same way, with nobody to ask. With the map on, a hub's own Link to lists our repeaters, bridges and hubs first, and picking one is the same thing from the other side: the node picked calls into that hub, by these rules. Sites with the map off keep that as **Add**, a button on the hub card. In the code, the routes, the stored actions and the API, a repeater's or partner hub's Link to is called `move`.
_Avoid_: Move, on the page ("moved by hand" is fine for what a person did)

**Unlink**
: Taking a hub off one link, from its menu: to another of our hubs, whichever end dialed it, or to an outside node the hub dialed. It is the same as **Remove** (the ✕ on a connection), which also works on people who dialed in. It puts nothing back, unlike ending a Scheduled link early.
_Avoid_: Disconnect, for a hub (that takes a repeater or bridge off every link)

**Talk time / Air time (RX time / TX time)**
: Talk time is how long a repeater's receiver was keyed by RF (on a hub, how long the transmissions it heard directly lasted). Air time (also TX time) is how long it transmitted for any reason, network audio and IDs included; on repeaters it is app_rpt's own `TxTimeToday`. On a site with node roles, repeater tiles and the Stats page call them **RX time** and **TX time**; a site without roles says talk time and air time on the Stats page. The hub cards' "On the air" line is not one of these figures.

**Control mode**
: How a Link to reaches a repeater (`control =`): `direct`, the default, sends the link commands to the repeater's own AMI login, or to `allstar-ami-gate`, which presents an AMI port; `hub` has the hubs dial and drop the repeater instead, for repeaters the dashboard can only read.

**Limited view**
: What someone who isn't logged in gets with `public = limited`: the live network and its activity, without what is about running the site (host facts, the root-helper flag, setup state) or its records (connection history, favorites and their activity). Not to be confused with a Visitor (a session class) or with an *operator account* (the login role), which, like every logged-in user, gets the full view its role allows. "Limited" here is about the site's `public` setting, not an operator account limited to certain nodes.

**Web SDR**
: A radio receiver that people listen to in their browser, showing the band around it as a waterfall, such as one running OpenWebRX. It isn't a node, carries no link and never transmits. "Receiver" alone keeps its other meaning here: the one on a repeater or node.
_Avoid_: receiver, alone, for this; WebSDR (the name of one such program)

**Web SDR dock**
: The part of the dashboard that shows a Web SDR's waterfall and plays what it hears, along the bottom of the window. Someone can hide it. A phone has a page of its own instead.
_Avoid_: drawer (that is Find & favorites)

**Band** (of a Web SDR)
: The stretch of frequencies one of its radios shows at a time, under the name its owner gave it, such as "70cm Repeaters". A radio has one band at a time, the same for everyone on it, so **changing the band** changes it for all of them. Switching to another of its radios is not that: it moves only the person who switches.
_Avoid_: profile (OpenWebRX's own word)

**Web SDR bookmark** (in the dock and its settings, just **bookmark**)
: A frequency the site chose to name on the Web SDR dock, with the mode to hear it in. The site's own repeaters aren't bookmarks. The Web SDR has bookmarks of its own, which the site can copy from: say "the Web SDR's own bookmarks" for those.
_Avoid_: mark (Stats and the map have marks of their own), favorite

**Live listen**
: Playing a hub's audio in the browser: everything that hub carries, whoever is talking and wherever they came in. Not built yet. A Web SDR plays one frequency instead, as it is heard over the air, whether or not that repeater is linked.
_Avoid_: listen, alone, for this; "off the air" for what a Web SDR hears (it also means that a station is down)

**Carrier floor**
: The RX level meter's zero for one key-up: the quietest 20 ms frame (`Min` in the driver's RxAudioStats) seen since the key-up's first second, digital silence (−96) aside. The driver measures its input before the DSP, so the carrier alone (CTCSS tone and noise) reads well above silence, and the floor stays there through speech. The tile draws the loudest frame from the floor up to 0 dBFS, and reads it as dB above the carrier. Not the squelch setting, and not a deviation in kHz.
