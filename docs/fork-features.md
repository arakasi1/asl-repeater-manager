# Fork features

This fork (`arakasi1/sm-elite`) adds the features below to upstream SM-Elite. Each one is general and opt-in where it changes what a site sees (see [ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md)): a site that configures nothing sees the stock page, apart from the general fixes marked as such. Each feature lands as one self-contained commit with its setting, docs and tests.

Each section names the feature, what it does, how to turn it on, and its settings.

<!-- One "## Feature name" section per feature, in the order they landed. Keep every entry when merging. -->

## Side panel order and visibility

The side panel lists Last heard, then Find a node, then Favorites, then Voters (hidden when there are no voters, as before). Find a node and Favorites show only to users who can control a node: operators and admins. Viewers and visitors who are not signed in see Last heard and Voters.

This is a general fix, so it applies to every site (see [ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md), "Exceptions"). There is no setting. Favorites are still read from the `[favorites]` folder as before, and the Display menu only offers the two panels to users who can see them.

## Quiet status block, machine stats in the header pill (general fix)

This is a general fix, so it applies to every site (see [ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md), "Exceptions"). There is no setting.

- The node status updater publishes an empty alert when SkywarnPlus-NG is off or has no alerts, instead of the orange "SkywarnPlus-NG Disabled" or red "No Alerts" lines. Real alerts still publish. The page also ignores those banners from older updaters and supermon-ng's own.
- A node with a real alert shows it as a small badge next to the card's title.
- CPU temperature, uptime, load and disk leave the cards. The health pill at the top of the page shows them for the SM-Elite machine: hover for the figures, click or tap to open them. It turns amber, then red, past set limits (65 °C and 75 °C; load of 1 and 2 per core; disk 80% and 90%). The Display settings for the old CPU, load and disk lines are gone.
- With `public = none` the pill is hidden on the login screen: `/api/health` leaves out the machine's figures until you log in (a general fix, see [ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md), "Exceptions"). Any reply without them hides the pill, so the page needs no setting for it.

See [Node status block](node-status.md) for the limits.

## Hub demo network

A second demo config, `config/hub-demo/smelite.ini`, simulates a linked network for checking the hub and repeater layout without touching a live site: a hub with two event hubs and a partner hub on its host, three repeaters linked into it, a partner repeater in the partner hub, which joins the hub part of the time, outside nodes and an app client, and a one-minute traffic script with RF key-ups that echo across every linked node, IDs and a kerchunk. The repeaters' simulated AMI logins are read-only, so the demo refuses commands sent to them.

- **Turn it on:** `python3 -m smelite --config config/hub-demo/smelite.ini` (add `--port` to run it beside the stock demo). Details in [Development](development.md#the-hub-demo).
- **Settings:** none. The stock demo (`config/smelite.ini`, nodes 1998 and 1999) is unchanged and stays the default.

## Audit log: results, logins, filters and CSV (general fix)

The action log (**System**, then **Action log**, admins only) records a result for every entry: done, refused, or failed. Logins are recorded whether they succeed or fail, with the address and the username as typed, even one that matches no account (it helps when someone can't log in; a password typed into the username box is kept too, cut to 32 characters, and such names are left out of the user filter list). A login lockout (too many failures from one address) is recorded once, as `login locked out` with the address. When a logged-in user's request to change something is turned away (wrong role, a node outside their limit, bad input) or Asterisk or the server fails to carry it out, the log gets a refused or failed entry under the same action name a success would have, with the reason. The page picks a time range, filters by user, action, node, and result, searches every field, and downloads the matching entries as CSV.

**Turn it on:** nothing to set. This is a general fix (see [ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md), "Exceptions"): it upgrades the existing admin-only action log on every site; the rest of the page is unchanged. Other refusals from visitors who are not logged in are not recorded.

**Settings:** `action_days` in `[history]` (default 90) sets how long entries are kept, as before. See [Action log](action-log.md).

## Node roles, labels and hub membership

Marks which of a site's nodes are hubs (nodes others join) and which are repeaters (nodes with a radio that join hubs), names them, and works out live which hubs each repeater is in. This is the base the later network features build on.

- **Turn it on:** give nodes a `role = hub` or `role = repeater` in `nodes.ini`. With no role anywhere, the page is unchanged.
- **What changes:** nodes are listed in the config file's order instead of by number; card titles, connection rows and the node pickers lead with each node's label and keep its number ("Ridge Hill · 1990"), while hub rows and Last heard put its tags and number first ([Tags first in hub rows and Last heard](#tags-first-in-hub-rows-and-last-heard)); a partner's repeater or hub shows its operator tag; each repeater's card says which hubs it is in ("In Hub", "Not in a hub" in red, or "On 1983 N0NET" for a repeater in no hub on an outside node it dialed), read from its established links, never configured. While the page is open, every hub and repeater is polled so membership stays current.
- **Settings** (per node in `nodes.ini`): `role`, `label`, `operator`, `exclusive` (repeaters, default `yes`), `control` (repeaters, default `direct`; read now, used by later network actions). Nodes in `multinodes` take these keys from a section named after their number with no `host`, which keeps the stanza's AMI login. See [Configuration](configuration.md#node-roles-labels-and-operators).

## Last heard by origin, short key-ups kept

Last heard shows one row per transmission, at its origin, instead of one row per node that heard it. A key-up whose audio came over a link from another node the site watches is an echo: it is still stored, one row per node as before, but grouped into its origin's row when Last heard is read ([ADR 0001](adr/0001-last-heard-merges-on-display-only.md)). The API and the live feed send transmissions with the nodes that heard them and, with node roles, the hubs that heard them directly, so a page that shows only the hub still lists a repeater's RF key-ups. With roles, rows read "Ridge Hill" with an `RF in` tag, with the hub under **Via**. An echo with no record on the node it came from (a node that can't be read) is still shown as its own row, so no rows are lost. Key-ups shorter than half a second are no longer dropped: every key-up is kept, and a key-up on a node's own receiver shorter than the kerchunk threshold is tagged "kerchunk" (with roles, only on repeaters); **Display** has a box to hide them. Repeaters are polled every 0.4 s.

- **Turn it on:** nothing to set (on by default, per [ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md)). A site whose nodes aren't linked to each other sees Last heard as before, apart from short key-ups now being kept and tagged.
- **Settings:** `kerchunk_seconds` in `[history]` (default 1.5). See [Last heard](last-heard.md).

## Repeater strip and hub cards

With node roles set, the main column shows the network instead of one card per node.

- **Repeater strip:** a tile per repeater, in config order: its label and operator tag, its number on the line below, the hubs it is in ("In Hub", "Not in a hub" in red, or "On 1983 N0NET" for a repeater in no hub on an outside node it dialed; a repeater with `exclusive = no` lists every hub it is linked to), an **RX** lamp (someone is keyed on its own input) and a **TX** lamp with the reason: Repeating (its own receiver), Network (audio from the hub), ID (an ID or telemetry) or Playback, and today's figures (see [Repeater tile figures and menu](#repeater-tile-figures-and-menu)). On a phone the strip is two tiles wide.
- **Hub cards:** one per hub, in config order. The header has the label, number, operator tag (a partner hub) and an "On the air:" line naming where the audio comes from (a repeater's RF, an outside node with its callsign, an app user), worked out on the server so echoes across linked nodes don't count as talkers. The hub's repeaters come first, then outside connections in compact rows (number and node description; app users as their callsign with an "app" tag), each with how long it has been connected and when it last talked ("Not since connecting" for a link that joined after its last over; see [Via column and "Not since connecting"](#via-column-and-not-since-connecting)). State and mode show only when unusual ("connecting", "monitor"). A hub with no connections collapses to one line. Clicking a row puts the node in Target, with the hub as the local node.
- **Full repeater cards** are hidden while a repeater sits plainly in its hub. One shows, as before, when the repeater is in no hub, is in several hubs while `exclusive = yes`, has any other link (an outside node, a link still connecting), or can't be read.
- **Turn it on:** give nodes a `role` in `nodes.ini` (see [Node roles](#node-roles-labels-and-hub-membership)). A site with no roles sees the card view unchanged; nodes with no role keep their cards on a site that has roles.
- **Settings:** none of its own. See [Configuration](configuration.md#node-roles-labels-and-operators).

## Daily totals and today's counters

The dashboard keeps a count for each day in `totals.db`, which is never pruned, so the counts outlive the Last heard entries they come from. Every node gets its own receiver's key-ups, the kerchunks among them, its talk time (how long its receiver was keyed), and its air time (how long its transmitter was keyed for any reason: repeating, network audio, IDs). With node roles, each hub also gets the transmissions it heard directly, their total length, and how many different outside nodes talked on it that day. Today's counts are rebuilt from Last heard at startup, so a restart loses none of them. Air time isn't in Last heard: a repeater's comes from app_rpt and loses nothing either (see [Air time from app_rpt](#air-time-from-app_rpt)), while on other nodes a restart can lose the last minute of it measured from polls. With roles, each repeater tile shows its overs, kerchunks, talk time (**RX time**) and air time (**TX time**), one per line (see [Repeater tile figures and menu](#repeater-tile-figures-and-menu)), and each hub card "Today 4 QSOs · 52 overs · 18:40 talk" (see [Overs and QSOs](#overs-and-qsos)). `GET /api/totals` returns the counts summed by day, week, month or year for a later Stats page. Last heard now keeps entries for 90 days by default instead of 30; that change is a general fix and applies to every site (see [ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md), "Exceptions").

- **Turn it on:** nothing to set (on by default, per [ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md)); it needs Last heard on (`[history] enabled = yes`, the default). A site with no roles gets the counts per node through the API and sees no change on the page.
- **Settings** in `[history]`: `timezone` (the zone days run in, such as `America/Denver`; blank, the default, uses the system's), `kerchunk_seconds` (default 1.5), `keep_days` (default now 90; a site set up by an older package has `keep_days = 30` written in its `smelite.ini` and keeps that until changed). The totals are in the "Last heard, daily totals and the action log" part of a [settings backup](backup.md). See [Last heard](last-heard.md#daily-totals).

## Manager verbs: Move, Add, Remove, Disconnect, Undo

With node roles set, operators and admins control the network from the strip and the hub cards, in the terms managers use, instead of app_rpt link codes.

- **Move** (in a repeater tile's menu) puts the repeater into another hub, or onto a node outside the network, replacing its hub link. It connects the new link permanently, waits until it is established, and only then drops the old one, so the repeater is never left off the air ([ADR 0002](adr/0002-moves-run-from-the-hub-until-the-gate-exists.md)). If the new link is refused or doesn't come up within 12 s, the attempt is cancelled and the old link is kept. Links to nodes outside the network are left alone; Disconnect drops those. A repeater with `exclusive = no` gets **Add** instead: the new hub is added and nothing is dropped.
- **Add** (on a hub card) links a node into the hub: a favorite, a directory search result, or one of our repeaters or partner hubs (which is moved there).
- **Partner hubs** (a hub with an `operator` tag, [ADR 0004](adr/0004-a-partner-joins-through-its-own-hub.md)) move like repeaters. **Move** on the partner hub's card joins it to another hub or takes it onto an outside node, replacing its link to the hub it was in; its repeater and outside nodes stay linked. Add on a club hub's card joins it, as does Add on the partner hub's card with a club hub picked, and ✕ on either card drops the join. Move and Add dial and drop through the partner hub's own AMI login; ✕ drops the join through the login of the hub whose card it is on, and Undo dials it again from there. Move and Add don't ask first, since its repeater stays in it; ✕ asks, as on any row.
- **✕** (on a hub connection) drops that one connection, after asking inline on the card: "Remove 1981 from Event 2? Yes / Cancel". It asks for every row, an outside node, a partner hub's join or a repeater in another hub too, so a stray click can't drop a live link. Cancel leaves the link up and sends nothing. App clients, which have no node number, have no ✕.
- **Disconnect** (in a repeater tile's menu) drops all of the repeater's links, after asking inline on the tile. With `control = hub` it drops only the hubs' links to it, since only the hubs can be told to drop; links the repeater made itself (to an outside node) stay.
- When Disconnect or a Move onto an outside node would leave a repeater in no hub, the question says so: "Disconnect Mesa Peak? It will be in no hub." Disconnect on a repeater already in no hub (a `direct` repeater on outside nodes only) asks "Disconnect Mesa Peak from every link?", and ✕ asks the same "Remove … from …?" whether or not it is the repeater's last hub. Each click asks one question at most. Move and Add run on one click unless they would leave a repeater in no hub.
- **Undo:** after a change, a toast offers Undo for 10 seconds. It reverses that user's last change (a monitor link comes back as a monitor link), reading the links again first. If someone has since moved a repeater the change moved, Undo is refused and logged as refused; if undoing would leave a repeater in no hub, it asks first, like the other verbs. Only the latest change can be undone, once.
- The pickers list the hubs (or, for Add, our repeaters and partner hubs, plus the club hubs on a partner hub's card) first, then favorites, then a node directory search, as number · callsign · description. Links are always permanent; there is no checkbox.
- **Who may act:** operators and admins, on nodes their account may control. A change must be allowed on every one of the site's nodes it touches: the repeater (or partner hub), the hub it joins and the hubs it leaves. Every action is logged with its result (`move`, `add to hub`, `remove from hub`, `disconnect repeater`, `undo`) and the link commands sent.
- **Control mode:** with `control = direct` (the default) the commands go to the repeater's own AMI login, so the repeater dials. With `control = hub` the hub dials the repeater and the old hub drops it, for repeaters whose login is read-only; such a repeater can only be moved between hubs, since no hub can make it dial an outside node. In the hub demo the repeaters use `hub`.
- **Behind an AMI gate:** when a repeater's AMI login passes through a gate that allows only certain link targets (for example `allstar-ami-gate`), the gate decides what Move, Add and Disconnect can reach in `direct` mode. Move or Add to a node the gate doesn't allow is refused before anything is dropped. Disconnect on a repeater with a link the gate won't drop stops partway, and the error names that link. A monitor-mode relink (as Undo can send) is refused if the gate has monitor off. Each refusal shows the gate's reason and lands in the action log.
- The old control bar became the admin-only [Advanced controls](#advanced-controls-announce-and-schedule-on-hub-menus).
- **Turn it on:** give nodes a `role` in `nodes.ini`. With no roles the routes don't exist (404) and the page is unchanged.
- **Settings** (per repeater in `nodes.ini`): `control` and `exclusive`; a partner hub takes `operator` and `exclusive`. See [Configuration](configuration.md#node-roles-labels-and-operators).

## Advanced controls, Announce and Schedule on hub menus

With node roles set, the old control bar (local node, target, Permanent and Disconnect first, Connect / Monitor / Local monitor / Disconnect / Disconnect all / DTMF, More commands) is retired for managers: the [manager verbs](#manager-verbs-move-add-remove-disconnect-undo) are their controls.

- **Operators** no longer see the control bar.
- **Admins** open it from **Settings ▾ → Advanced controls…**, a popup that takes no room on the page. It works as the bar always has, with Who can connect (and DVSwitch, where a bridge is set up) beside it, and closes like every other popup: ✕, Escape or a click outside, with focus back on Settings. A target typed there is kept when it closes, and Find a node and Favorites still fill it in. The menu item shows only to admins who may control one of the nodes shown.
- **Announce and Schedule** move to a **More** menu on each hub card, with that hub as the node: Announce plays on the hub (no node picker), and Schedule opens with the hub picked. The menu shows only to users who may control that hub.
- **Refused to non-admins on the server:** Disconnect all, DTMF, Monitor, Local monitor, `commands.ini` commands (**More commands**), and Connect with Disconnect first (which sends a Disconnect all first). They answer 403 and the refusal is in the action log. The scheduler follows the same rule: operators aren't offered a scheduled Disconnect all, Monitor, Local monitor or Command, can't save, Run now, pause or resume one (a resumed job runs as its owner, who may be an admin), and such a job an operator saved before roles were set is skipped when it comes due ("skipped: only admins may schedule disconnect all on a hub network"). Every other control bar route (Connect, Disconnect) still works for operators. The page doesn't offer what the server would refuse: Find a node shows operators no Monitor button, and their schedule list shows only Edit and Remove for such a job.
- **Refused by the node:** when Asterisk or an AMI gate in front of it (such as `allstar-ami-gate`) refuses a Connect, Monitor, Disconnect or DTMF, the result box shows the node's or gate's reason (for example "Error: 1981 is not in connect targets"), and the action log records the command as failed with that reason. This works the same on every site, with or without roles.
- **A hub without the root helper:** saving typed text and uploading sounds go through the [root helper](admin.md#root-access). On a site with roles, the dashboard checks the helper when an admin opens Announce; when `[admin] enabled = no`, or the helper doesn't answer (no sudoers rule), Save and Upload are hidden and the dialog says why. Typed speech and the sounds already in the sounds folder still play, since neither needs the helper.
- **Turn it on:** give nodes a `role` in `nodes.ini`. With no roles the control bar, Announce and Schedule are unchanged, operators may still Disconnect all, send DTMF, monitor and run `commands.ini` commands, and the Announce dialog never checks the helper.
- **Settings:** none of its own; `[admin] enabled` decides whether Announce offers saving and uploading on a site with roles.

## Connection history

Records a session for every link on the watched nodes: who (node number or app user's callsign) and their description, the node it's on, when it connected and dropped, the key-ups and talk time heard from it, the IP address, and a class: **Club** (another of the site's nodes), **Partner** (the far end is a hub or repeater with an `operator` tag), **Member** (in the allowlists of the hubs without an `operator` tag, `allowlist/<hub>`, exact node number or callsign; with no hubs, every node's allowlist but a partner's) or **Visitor**. A partner's allowlist makes no Members, and a club member is a Member on the partner's nodes too ([ADR 0004](adr/0004-a-partner-joins-through-its-own-hub.md)). A **Connections** button at the top of the page opens the history with time ranges from the past hour to 90 days, filters for node, class and active or ended, search, and CSV. Active sessions read "Active". A restart carries on with links still up instead of starting new sessions. Each new session counts once in its node's daily totals as `sessions_club`, `sessions_partner`, `sessions_member` or `sessions_visitor`.

- **Who sees addresses:** operators and admins only, in the page, the API and the CSV, and only they can search by address. Viewers and visitors get no IP field at all.
- **Change on every site (general fix):** the page's live connection no longer carries link IP addresses, whether or not this feature is on (see [ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md), "Exceptions"). The page never showed them, but with `public = read` anyone could read them from it.
- **Turn it on:** `[sessions] enabled = yes` in `smelite.ini`. Off by default, since it stores visitors' IP addresses ([ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md)). With it off nothing is recorded, the button is hidden and `/api/sessions` answers `{"enabled": false}`. The hub demo has it on.
- **Settings** in `[sessions]`: `enabled` (default `no`), `keep_days` (default 90). Sessions are in the "Last heard, daily totals, connection history and the action log" part of a [settings backup](backup.md). See [Connection history](connection-history.md).
- **Operators limited to certain nodes** get addresses (and ISPs) only for sessions on those nodes, and can search by them only there.

## ISP for connection sessions

Adds the ISP (the network owner) to each [connection history](#connection-history) session, looked up once when the session starts in DB-IP's free **IP to ASN Lite** database, an offline file read with `python3-maxminddb`. No address is sent to any outside service. Operators and admins see an ISP column in the history page and CSV, with a credit to DB-IP under the table, and can search by ISP; viewers never receive it. Only globally routable addresses get one: a private, CGNAT (a tailnet), link-local or ULA address stays blank.

The ISP also shows, to the same people, in parentheses after a hub row's description (see [ISP in parentheses, no links on our repeaters' rows](#isp-in-parentheses-no-links-on-our-repeaters-rows)), beside a repeater tile's "On <node>" line when it is in no hub, and on Last heard's app user rows (from the session open when they talked; node rows get none), as small muted text. The page fetches it from `GET /api/isps`, never over the live connection, so viewers and visitors who aren't logged in (under `public = read` or `limited`) never receive it. On a site with no roles only the Last heard part applies, and only with connection history on. See [Connection history: Where else the ISP shows](connection-history.md#where-else-the-isp-shows).

- **Turn it on:** put the database at `/var/lib/sm-elite/dbip-asn-lite.mmdb`, by hand or with the monthly download: `sudo systemctl enable --now sm-elite-isp-update.timer`. The timer is installed **off**, since it fetches from the internet ([ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md)). With no file the ISP stays blank and the page has no ISP column. Connection history must be on.
- **Settings** in `[sessions]`: `isp_database` (default `dbip-asn-lite.mmdb` in the data folder). See [Connection history: ISP](connection-history.md#isp).
- **Packaging:** the `.deb` recommends `python3-maxminddb` (without it, ISPs stay blank) and ships `sm-elite-isp-update.service` and `.timer` (disabled), which run `/usr/lib/sm-elite/isp_update.py` as `smelite`. A failed download keeps the old file.
- **Credit:** the data is by [DB-IP](https://db-ip.com), CC BY 4.0.

## Daylight theme, site stylesheet, theme fonts and phone layout

Generic branding hooks ([ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md)): a club gets its look from config, not from a branded theme in the code.

- **Daylight theme:** a new built-in light theme, listed in **Theme**, now a high-contrast theme for a phone in direct sun (see [Reworked built-in themes](#reworked-built-in-themes-general-fix)): black on white, firm borders, and one deep cobalt meaning "on the air" (local and network transmit, keyed rows, live Last heard rows, the RX and TX lamps). The stock theme is still dark.
- **Site stylesheet:** if `/etc/sm-elite/custom.css` exists, the page loads it after its own CSS, like Allmon3's `custom.css`. With no file the page is byte-for-byte the same. Fonts it uses go in `/etc/sm-elite/fonts/` and are served from the dashboard's own address; nothing is fetched from the internet.
- **Theme label hook:** the page's `<html>` carries `data-theme-label`, the theme's name as a slug (`Club Night` gives `club-night`), so a site stylesheet can style one theme only, such as a club theme's header band. Nothing changes without a stylesheet that uses it.
- **Theme fonts:** a custom theme can name a font family (**Font** in the theme editor). It goes with the theme when exported, imported or made the site default. Only plain family names (letters, digits, spaces, hyphens) are accepted.
- **Phone layout** (sites with node roles): below 640 px the page runs repeater strip (two tiles wide), hub cards, then Last heard; Find a node and Favorites are in their drawer (see [Find & favorites drawer](#find--favorites-drawer)), which fills the screen. Every control in them is at least 44 px tall (a tile's menu button and its Move and Disconnect, Add, More, ✕, the Yes/Cancel questions, Undo, and the drawer's fields and buttons), and Move and Add open their picker as a sheet from the bottom of the screen. A site with no roles keeps today's phone page.
- **Turn it on:** pick Daylight in **Theme** (admins can make it the site default); create `custom.css`; type a font name in a custom theme. The phone layout comes with node roles.
- **Settings:** `stylesheet` in `[site]` (default `custom.css` beside `smelite.ini`). See [Themes](themes.md#site-stylesheet-and-fonts).

## Stats page

A **Stats** button at the top of the page opens a day, week, month or year of the daily totals, for everyone who can see the dashboard: per repeater, overs with kerchunks stacked, talk time, air time and the QSOs it took part in, plus overs by day (or by month for a year); per hub, QSOs with the longest and average, overs, talk time, outside talkers on the busiest day, QSOs by day, sessions by class and the busiest outside talkers (visitors and members, by talk time, from connection history). "Compare with the previous period" sets each figure beside the period before, or the same stretch of it while the period is still running. Built only on the daily totals, so a year never scans Last heard. The talker list never carries an IP address or ISP, for any role. Charts are plain HTML and CSS.

- **Turn it on:** on by default for sites with node roles; a site without roles sets `[history] stats_page = yes`. It needs Last heard on. A site without roles sees no change until it does.
- **Settings** in `[history]`: `stats_page` (`auto`, the default: on with roles; `yes`; `no`). Sessions and talkers need `[sessions] enabled = yes`; with it off the page says so. Talkers cover only the sessions still kept (`[sessions] keep_days`, 90 by default). See [Stats](stats.md).

## Air time from app_rpt

Each repeater's air time (`tx_seconds` in the daily totals: how long its transmitter was keyed, for any reason) comes from app_rpt's own count, `TxTimeToday`, instead of being measured from polls. SM-Elite reads it with `RptStatus` / `NodeStat` every few seconds, which a read-only AMI login allows, and adds the change since the last read, so short transmissions between polls are no longer missed. A count that goes down (Asterisk restarted, or the node's midnight) is added from 0. The last reading is saved with the totals, so a restart of SM-Elite neither loses nor repeats air time, and a reading taken after SM-Elite was down across a reset is added from 0. The Stats page calls the figure **Air time**.

- **Turn it on:** give nodes `role = repeater` in `nodes.ini`. A site with no roles never sends `NodeStat`, and its TX time is measured from polls as before. Hubs and nodes without a role are measured from polls too.
- **Fallback:** a repeater whose login refuses `NodeStat`, or that sends a reply without the count or doesn't answer, goes back to polled air time and is asked again a minute later. A failed `NodeStat` never fails the node's poll, never marks it down and never holds off its AMI connection.
- **AMI sessions:** `NodeStat` goes out on a second manager session per host, beside the one that polls, so a slow or failed read never holds up polling. An Asterisk whose `manager.conf` sets `allowmultiplelogin = no` in `[general]` refuses that second login, and its repeaters stay on polled air time.
- **Not used:** app_rpt's `KeyupsToday` (transmitter key-ups) and `KerchunksToday` (local overs that reach a courtesy tone) count other things than SM-Elite's key-ups and kerchunks, which SM-Elite counts itself (see the [glossary](../GLOSSARY.md) and [exact key-ups](#exact-key-ups-from-key-events)).
- **Settings** in `[history]`: `nodestat_seconds` (default 5). See [Last heard: daily totals](last-heard.md#daily-totals) and [Stats](stats.md#how-exact-the-counts-are).
- **Hub demo:** its nodes answer `NodeStat` with the air time the traffic script gives them.

## Overs and QSOs

The page describes repeater activity the way hams talk about it. **Overs** replace key-ups on the repeater tiles, hub cards and Stats page: an over is a key-up that isn't a kerchunk, so "47 key-ups · 10 kerchunks" now reads "37 overs · 10 kerchunks". A hub's overs are the transmissions it heard directly, less the kerchunks among them. **QSOs** are new: a stretch of traffic on a hub with at least 5 minutes of quiet on either side, holding at least two overs. A transmission that starts 5 minutes or more after the hub's previous one ended begins a new stretch; outside talkers on the hub count as overs, and kerchunks keep a stretch going without being overs. One over and then quiet is a call nobody answered, not a QSO. QSOs are counted per hub in the daily totals, on the day they started, with their total and longest length; each repeater also counts the QSOs it took part in (those holding one of its overs). Today's QSOs are recounted from Last heard at startup with the other counts.

- **Where:** repeater tiles show Overs, Kerchunks, RX time (talk time) and TX time (air time), one per line; hub cards "QSOs · overs · talk", with a hover note saying what a QSO is. The Stats page shows overs with kerchunks stacked, RX time (talk time), TX time (air time) and QSOs taken part in per repeater, and per hub QSOs (by day too, with the period comparison), the longest and average QSO, overs and talk time. The busiest talkers list says overs.
- **Turn it on:** give nodes a `role` in `nodes.ini`; QSOs need hubs. A site with no roles and the Stats page off sees no change. A site without roles that turned the Stats page on (`[history] stats_page = yes`) sees overs instead of key-ups there, and no QSOs.
- **Settings** in `[history]`: `qso_quiet_seconds` (default 300), the quiet that ends a QSO. It is independent of the kerchunk filter's `first_keyup_inactivity_time` on the repeaters. See [Last heard: QSOs](last-heard.md#qsos) and [Stats](stats.md).
- **Daily totals:** hubs get `transmission_kerchunks`, `qsos`, `qso_seconds` and `qso_longest_seconds`; repeaters `qsos`. Days counted before this have no hub kerchunks, so their overs on the Stats page are all their transmissions, and they have no QSOs.
- **Hub demo:** sets `qso_quiet_seconds = 15`, since its one-minute traffic script is never quiet for 5 minutes.

## Exact key-ups from key events

A repeater's local RF key-ups come from app_rpt's AMI key events instead of polls, so every key-up counts, however short, kerchunks included. A poll only sees the receiver keyed if it lands while the key-up lasts, and the short key-ups it misses are the kerchunks the counts are meant to show. app_rpt sends `RPT_RXKEYED` with `EventValue` 1, then 0, on every change, even for key-ups its kerchunk filter keeps off the air. SM-Elite keeps one session per AMI host with `Events: call` and turns each 1 → 0 pair into a local key-up, timed by SM-Elite's clock when each event arrives (`LastKeyedTime` only moves for key-ups that pass the filter). They are Last heard's RF rows and feed key-ups, kerchunks, overs, talk time and QSOs just as polled ones did, the startup recount included.

- **Turn it on:** give nodes `role = repeater` in `nodes.ini`; key events are on for them unless `key_events = no`. The login needs `read = call` in `manager.conf`. A site with no roles opens no event sessions and sees no change.
- **No minimum length, one debounce:** a 21 ms pair is a key-up, and a kerchunk. An RX 1 within 100 ms of the same node's 0 continues that key-up. Neither is a setting.
- **Not key-ups:** `RPT_TXKEYED` and `RPT_ETXKEYED` (IDs, telemetry, the repeat itself) never make one.
- **Fallback:** while a repeater's session is down or hasn't connected, polls count its key-ups as before, and the session is tried again every 15 s. One source owns each key-up, so none counts twice: a key-up the poll had open when the session came up stays the poll's until it ends; one the listener had open when the session dropped passes to the poll, which carries it on if it still sees RX and otherwise ends it at the drop. Failure and recovery are logged once each.
- **Login without `read = call`:** Asterisk accepts it but sends no events. When polls see the receiver keyed for a second and the session has sent nothing for that repeater, SM-Elite logs a warning once and counts that repeater from polls until the session reconnects; the key-up that showed it counts once.
- **AMI sessions:** the event session is one more login per host, beside the poll's and air time's. It logs in only after a poll of that host has answered, after a drop too, so the poll always holds the first login. An Asterisk whose `manager.conf` sets `allowmultiplelogin = no` in `[general]` then refuses the event session, and its repeaters stay on polls.
- **Settings:** `key_events = no` on a repeater in `nodes.ini` (in its stanza, or its own section under `multinodes`). See [Configuration](configuration.md#node-roles-labels-and-operators) and [Last heard: polling](last-heard.md#polling).
- **Hub demo:** its repeaters send key events from the traffic script, including a 50 ms tap on Ridge Hill each minute that app_rpt's filter would keep off the air, so Last heard shows a kerchunk only key events see.

## RX level meter on repeater tiles

While a repeater's RX lamp is lit, its tile shows how far the talker rises above the carrier. The bar is the loudest 20 ms frame of the last second, a tick marks the peak (held 1.5 s), the reading is the bar in dB above the carrier (`+12 dB`), and a red **CLIP** shows for 2 s after any clipped sample. The bar starts at the key-up's *carrier floor*, its quietest frame, and runs to 0 dBFS. The driver measures its input before its DSP, so the carrier alone, CTCSS tone and noise, reads well above silence (often 20 to 30 dB above the −60 end of a fixed scale) and holds there through speech, so on a fixed scale voice moved the bar only a few dB. Digital silence (−96) never sets the floor. The bar's start is kept between −60 and −18 dBFS, so a quiet input or a hot carrier still leaves a usable bar, and the reading is measured from that same start. The end of the track above the −3 dBFS peak target is shaded, so the tick in the shade means the peak is too hot, and the bar and reading turn amber past the targets in the ASL USB-interface docs: average −12 dBFS, peak −3 dBFS, no clips. These stay in absolute dBFS. Hover for the figures, the carrier floor included.

The reading isn't a deviation in kHz. That needs the driver's level after its DSP, which only an interactive tune-menu item gives today.

- **Where the figures come from:** the USB driver's tune menu item Y, `radio tune menu-support Y` (chan_usbradio) or `susb tune menu-support Y` (chan_simpleusb). It prints one line, `RxAudioStats: Pk -2.1  Avg Pwr -32  Min -60  Max -12  dBFS  ClipCnt 0`, and changes no setting. The figures cover the last second of ADC input, before the driver's DSP. ClipCnt is the clipped samples in that second, not a running total, and silence reads −96. The command names no node: it reads the driver's *active* USB device, so on a host with several USB nodes the reading follows whichever is active.
- **When it polls:** about five times a second, one request at a time, only while a poll sees the repeater's RX keyed and a page is watching it. The first second of each key-up isn't shown: the driver's window still holds the squelch noise from before the carrier came up, which reads hot with a peak near 0 dBFS. Each reading is shown half a second late, and the ones still waiting when RX drops are dropped too, since the squelch noise is back by the time a poll sees RX off. So the bar runs about half a second behind the voice, and a key-up shorter than 1.5 s shows no meter. It stops when RX drops, or 3 s after polls stop reporting, and the tile clears. It uses an AMI session of its own per host, beside the poll's, so it never slows a poll.
- **Refusals are quiet:** a reply without the stats line means the meter isn't available on that node. That covers [`allstar-ami-gate`](https://github.com/arakasi1/allstar-ami-gate) with `[rx_audio_stats]` off or missing, a node without that driver, and a node with no USB device. It is logged once at INFO, nothing shows on the tile, and the node is asked again 5 minutes later, the next time its RX is keyed. A dropped connection is retried after 30 s without a log line, since the poll already reports a node that is down.
- **Through allstar-ami-gate:** turn on `[rx_audio_stats]` in the gate. It lets any login run exactly those two commands, the read-only one included, and doesn't log them, so confirm the polling from SM-Elite's side.
- **Who sees it:** everyone who can see the strip, including people who aren't logged in with `public = read` or `limited`.
- **Turn it on:** `rx_meter = usbradio` or `rx_meter = simpleusb` on a `role = repeater` node in `nodes.ini` (in its stanza, or its own section under `multinodes`). Off by default (`no`). Nodes without `role = repeater` never poll it, and a site with no roles sees no change. See [Configuration](configuration.md#node-roles-labels-and-operators).
- **Hub demo:** Ridge Hill (a hot talker who clips) and Mesa Peak (a weak one) are metered. Canyon Point is set to `simpleusb` on a demo node that only has usbradio, so it shows the quiet refusal.

## Command templates only for operator accounts (general fix)

`commands.ini` templates (the **More commands** menu and the Schedule Command action) are sent only to operator accounts and admins. `GET /api/commands` answers 401 to everyone else, and the page's bootstrap carries an empty list for someone who isn't logged in and for viewers. Before, with `public = read`, anyone could read every raw template. The control bar shows only for operator accounts and admins, so what they see is unchanged.

This is a general fix, so it applies to every site (see [ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md), "Exceptions"). There is no setting.

## Host vars off the live connection (general fix)

This is a general fix, so it applies to every site (see [ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md), "Exceptions"). There is no setting. A node's live connection no longer carries its host `vars` (`cpu_temp`, `cpu_up`, `cpu_load`, `ALERT`, `WX`, `DISK`). The page never read them, but with `public = read` anyone could. The `status` block is cut to `alert` and `wx`, the only parts the page shows; its temperature, load, disk and uptime stay on the server. The machine stats in the header pill come from the host health check and are unchanged.

## Public = limited

A third `[server] public` value for a dashboard open to the internet. With `public = limited`, someone who isn't logged in sees the live network and its activity (node cards, links, who's keyed, the network strip, Last heard, today's counters and the Stats page), and the server leaves out what is about running the site and its records:

- **Startup data** without the root-helper flag, the setup state and the setup-code path. The [site tag](#site-tag) stays: it names the site publishing the page, like its title. So does a partner's operator tag, with its [colour](#colour-with-meaning-on-tags-and-rows): where a partner's repeater and one of yours share a site name, the tag is how a visitor tells them apart.
- **The health check** with its "ok" answer and no host facts, so the page shows no health pill. The live connection sends no [repeater health dots](#health-dot-on-repeater-tiles) either.
- **Connection history and favorites** refused with "login required" (the history list and its CSV, the favorites files and the favorites "watch" call). The startup data reports connection history as off and lists no favorites files, so the page shows no **Connections** button, and the live connection sends no favorites activity, on connect or later.

Logged-in viewers, operator accounts and admins get exactly what they get with `read`. See [Who sees what](users.md#who-sees-what).

- **Turn it on:** `public = limited` in `[server]`. Create the admin account first: the page offers no first-run setup to someone who isn't logged in with `limited`.
- **Settings:** `public` (`read`, the default; `limited`; `none`). An unknown value still means `read`, and sites with `read` or `none` see no change.
- **Live connections:** someone who isn't logged in may hold 10 per client address. The address is the one after [trusted-proxy](configuration.md) handling, so behind a tunnel or reverse proxy it is the client's own, not the proxy's. An IPv6 client counts per /64 network, since it can pick any address in its /64; an IPv4 client counts per address. The next connection is refused with HTTP 429 before the websocket opens, and nothing is logged as an error; closing a connection frees its slot. Logged-in users aren't capped, and `read` and `none` have no cap.

## Failed attempts counted per IPv6 /64 (general fix)

The limit of 8 failed attempts in 5 minutes counts an IPv6 client by its /64 network instead of its exact address, since a client given a /64 can pick any address in it. It covers logins, first-run setup with a setup code, changing your own password, and the password re-check before admin tools. An IPv4 client still counts per address, and an IPv4-mapped IPv6 address counts as its IPv4 address. The action log keeps each client's full address. The /64 width is fixed.

This is a general fix, so it applies to every site (see [ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md), "Exceptions"). There is no setting.

## Health dot on repeater tiles

Each repeater's tile, and its full card when one shows, has a small dot for the health of the repeater's own machine: green, amber or red on the header pill's limits (65 °C and 75 °C; load of 1 and 2 per core; disk 80% and 90%), the worst figure deciding. Hover the dot for the figures (CPU temperature, the three load averages with the core count, disk use and uptime), or click or tap it to open them. The header pill still describes the dashboard's own machine.

- **Where the figures come from:** the node's own `cpu_temp`, `cpu_load`, `cpu_up` and `DISK` app_rpt variables, in the node status updater's format (supermon-ng's, or [`allstar-ami-gate`](https://github.com/arakasi1/allstar-ami-gate)'s optional node stats), read from each poll's `RptStatus` reply. A temperature in °F is converted to °C for the limits. Load is per core from the node's `cpu_cores` variable; a node that doesn't publish it counts as one core. A figure that can't be read is left out, and a repeater with no temperature, load or disk figure gets no dot (uptime alone has nothing to colour it by).
- **Who sees it:** the same people as the header pill (`may_see_host`): everyone logged in, and people who aren't logged in only with `public = read`. The server works out each dot and sends only that, on the live connection's `repeater_health` message, to pages allowed to see it. With `public = limited` or `none`, someone who isn't logged in gets no dot, and the figures reach neither their startup data nor their live connection. The variables themselves stay off the live connection for everyone, as before (see [Host vars off the live connection](#host-vars-off-the-live-connection-general-fix)).
- **Turn it on:** give repeaters `role = repeater` in `nodes.ini` and have the nodes publish the variables. Nodes without `role = repeater` never get a dot, and a site with no roles sees no change, even when its nodes publish. There is no setting.
- **Hub demo:** Ridge Hill is green, Mesa Peak amber (its temperature is published in °F), and Valley red (high load on one core, and a nearly full disk). Canyon Point publishes nothing and has no dot. The stock demo has no roles, so it shows none.

See [Node status block](node-status.md) for the limits.

## Links to AllStarLink stats and the bubble chart (general change)

Each AllStar node number on the page has two small links beside it: **stats**, AllStarLink's page for the node with its live connections (`https://stats.allstarlink.org/stats/<node>`), and **map**, AllStarLink's bubble chart of everything linked to it (`https://stats.allstarlink.org/stats/<node>/networkMap`). The link map on a node card draws only direct links, so the bubble chart is how to see the network behind a net.

- **Where:** hub card rows, a node card's connection table, and the From (or Node) column of Last heard. A hub row for one of our own repeaters has none; its tile's **⋯** menu has them instead (see [ISP in parentheses, no links on our repeaters' rows](#isp-in-parentheses-no-links-on-our-repeaters-rows)).
- **Plain links:** they open in a new tab (`rel="noopener"`) in the visitor's own browser. The dashboard fetches nothing from the internet and the page's content security policy is unchanged.
- **Only real nodes:** an entry that isn't a number, such as an app user's callsign, gets no links.
- **Who sees them:** everyone, including people who aren't logged in with `public = limited`, since the stats are public data. The server sends nothing new.
- **Settings:** none. This is a general change, so it applies to every site (see [ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md), "Exceptions").

## Import app_rpt's activity logs

A command, `python3 -m smelite import-archive <folder>`, reads app_rpt's activity logs (`archivedir`: `<folder>/<node>/YYYYMMDD.txt`) into the daily totals, connection history and Last heard, so the days before the dashboard was installed show on the Stats, Connections and Last heard pages. Each node's own key-ups (`RXKEY,MAIN` to `RXUNKEY,MAIN`) become its key-ups, kerchunks (by the live kerchunk rule) and talk time for the day they started. It fills only the days before the first day each store holds for each node, never today, so running it again changes nothing. `--map OLD=NEW,FROM..TO` counts a renumbered node's old logs under its new number for the days given, and `--dry-run` prints what would be imported and writes nothing. Lines it can't read, and events it doesn't import, are skipped and counted in its report.

- **Turn it on:** nothing to set: it does nothing until you run it. Stop the service first and run it as the service's user. It refuses to run while the service or another import holds the stores, which the service now holds (shared) while it runs; a service started during an import waits for it to finish.
- **Connection history:** with `[sessions] enabled = yes`, each link (`LINK` in, `LINKTRX` or a monitor link out, to `LINKDISC`, or to a `STARTUP`, since app_rpt logs no disconnect when Asterisk stops) becomes a session with its key-ups and talk time, kept once on the hub end and classed by the live rule, with its count by class in the daily totals. Members come from today's allowlists, read over AMI from the same nodes as live, since the logs don't say who was on them that day. Sessions have no IP or ISP.
- **Last heard:** every node's own key-ups and its key-ups from links, with their length; with node roles, a link's key-ups carry its class.
- **Not imported:** hubs' transmissions and QSOs (so nets too). `--recount` counts them from Last heard afterwards.
- **Part of a day:** `import-archive <folder> --window FROM..TO` (days, or local times like `2026-12-07T10:30`) fills connection history and Last heard with what started between two times, part of a day included, for the hours before a store began recording. It skips what the stores already hold: a key-up overlapping a stored one on the same node from the same source (give or take 2 seconds), a session overlapping a stored one on the same node with the same far end (a session left open counts as still running). It adds session counts by class for the sessions it adds, never writes key-up totals, and never fills today. Running it again changes nothing; its report ends with the `--recount` to run.
- **Transmitter time:** `import-archive <folder> --tx [FROM..TO]` does only this job: it adds up each node's own transmitter keys (`TXKEY,MAIN` to `TXUNKEY,MAIN`, with `--map` applied) by the day they started, and writes air time for watched nodes on days that have none stored, never today. Keys still open at a `STARTUP` or where the logs end aren't counted, and the report counts them.
- **Splitting a node that served as repeater and hub:** `import-archive --split H=R,FROM..TO` (with node roles) shares out the stored days a repeater R also stood in as hub H, the way live recording keeps a repeater on a hub. R keeps its own receiver's key-ups, and each is copied to H as from R. Its other key-ups and its sessions move to H with their classes, each key-up leaving one from H on R. Other nodes' rows and sessions with R at the far end name H instead. Session counts by class follow the sessions, and R's key-ups, kerchunks, talk and air time stay. It refuses unless H is a hub and R a repeater, and when H already holds records on those days unless given `--merge`. Running it again changes nothing; run `--recount` on the days afterwards for H's hub figures, QSOs and nets.
- **Recounting past days:** `import-archive --recount [FROM..TO]` recounts each past day that still has Last heard rows (up to yesterday, or the days given): its hub figures, QSOs and nets, with each QSO's length, the way the service recounts today at startup. Node figures, air time and sessions by class stay as stored. Days with no rows, and the oldest days `keep_days` may have cut short, are left alone and named. It fills in the hub figures of imported days, and the nets of days counted before QSO lengths were kept. Like the rename, it runs on its own; `--dry-run` reports each day's change and writes nothing.
- **Renaming a node's history:** `import-archive --rename OLD=NEW` moves everything the dashboard holds under a renumbered node's old number (daily totals with QSOs and sessions by class, Last heard and connection history, as the node and as the far end) to its new number. It refuses when the new number already has records unless given `--merge`, which adds them together and reports the days that merged; `--dry-run` prints the rows it would move. The action log and settings (scheduled jobs, users' node limits, favorites) are left alone.
- **Settings:** none. It reads `[history] timezone`, `kerchunk_seconds` and `keep_days`, and `[sessions] enabled` and `keep_days`, like the service. See [Import app_rpt's activity logs](import-archive.md), which also lists what the logs can't tell.

## Via column and "Not since connecting"

Wording fixes on sites with node roles.

- **Via:** Last heard's **Hub** column is now **Via**. It reads correctly for a hub, an event hub or a repeater's direct link. The cells are just the names, with no "in" or "via": "Hub", "Event 1", or a repeater's direct link and its hub ("Valley · Valley Hub").
- **Not since connecting:** app_rpt starts a link's timers when the link joins, so a hub card row read "Never" in **Last talked** for a link that joined minutes ago, even when that node had talked on the hub earlier. Such a row reads "Not since connecting" (it said "Not since joining" at first), and hovering it shows when the node last talked there. "Never" is kept for a node with no over on that hub in Last heard. The live connection's `network_view` message carries `last_over`: for each hub, its links with no over since they joined, with when that node's last over on the hub ended. It is read from Last heard once per link and kept current as overs are stored. With Last heard turned off, the server can't tell the two apart, so `last_over` is left out and rows read "Never" as before.
- **App and RF in tags:** Last heard and a hub card's "On the air" line tag an app user (a client with no node number: IAXRPT, DVSwitch, a web transceiver) with the same small `app` tag the hub rows use, where the page read "Direct client", and tag audio that came in on a repeater's own receiver with `RF in`, where it ended in a bare "RF". The server still sends "Direct client" as the description; a site with no roles keeps it, and the bare "RF".
- **Who sees it:** everyone who sees the hub cards, including people who aren't logged in with `public = limited`. It comes from Last heard, which `limited` keeps open.
- **Turn it on:** give nodes a `role` in `nodes.ini`. The Via column and the hub cards show only with roles, so a site with no roles sees no change. There is no setting.

## Link classes by direction

Every link on a site with node roles gets a class from its far end and its direction, as app_rpt reports it in each node's link list (`OUT` when this node dialed, `IN` when the far end did): **Partner** (the far end has an `operator` tag), **Club** (one of the site's own nodes, whichever end dialed), **Linked** (a hub or repeater dialed it out to an outside node, such as a net), **Member** (it dialed in and is on a club hub's allowlist; only with connection history on) or **Visitor** (everyone else). A link keeps the class it had when it opened.

- **Hub rows and Last heard:** each row on a hub card carries its class as a small tag, each class in a colour of its own ([Colour with meaning](#colour-with-meaning-on-tags-and-rows)), except that a site or partner tag stands in for Club or Partner ([Tags first](#tags-first-in-hub-rows-and-last-heard)). In Last heard an outside talker's row carries the class its link had when it keyed up, and keeps it after the link drops. Someone who isn't logged in sees the tags too under `public = limited`: membership isn't a login.
- **Connection history:** sessions are classed by the same rule, and Linked joins the class filter, the CSV and the daily totals (`sessions_linked`). On the Stats page Linked gets its own row in sessions by class, and a Linked node counts among the busiest outside talkers.
- **Turn it on:** give nodes a `role` in `nodes.ini`. Member tags need the hubs' allowlists, which the dashboard reads only with connection history on, as before; with it off, someone who dialed in and isn't ours or a partner's reads Visitor. A site with no roles sees no change: no tags and no Linked class. This reaches every site with roles (see [ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md), "Exceptions"). There is no setting.
- **Hub demo:** Event 1 has dialed out to an outside net (1983), and Canyon Point to a statewide net (1986) part of the time, so they show Linked; the hub's outside node on its allowlist is a Member, and its listening post a Visitor. The stock demo has no roles, so it shows no tags.

See [Connection history](connection-history.md#class) for the rule in full.

## Site tag

A partner's nodes carry its `operator` tag ("VRA"), while the site's own carried none, so the page read as if only the partner had a name. `site_tag` in `[site]` gives the site's own hubs and repeaters a tag of their own, such as a club's initials.

- **Where it shows:** every node with a `role` and no `operator` carries the tag wherever a partner's operator tag shows: after its label on repeater tiles, hub cards, node cards, connection rows and the Move and Add picker's list of your own nodes, and first, in place of the link's class tag (Club) and before the number, in hub rows and Last heard's RF rows ([Tags first](#tags-first-in-hub-rows-and-last-heard)).
- **Display only:** it changes no class, partner rule or permission. A node with the site tag is still Club, is never a partner, and the manager verbs treat it as before.
- **Who sees it:** everyone who sees the page, including people who aren't logged in under `public = limited`, who see partners' operator tags too.
- **Turn it on:** `site_tag = <text>` in `[site]`, on a site with node roles. Without it, or on a site with no roles, nothing changes.
- **Hub demo:** the demo's own nodes carry the made-up tag `HDC`, the partner's `VRA`.

## Linked nets in Last heard and on repeater tiles

Two wording changes for Linked nodes (see [Link classes by direction](#link-classes-by-direction)) on sites with node roles.

- **Last heard:** a Linked node is many stations behind one link, so its row reads "1983 (+12 linked)": the node and how many nodes sat behind it when the over started. The API and the live feed send the count as `linked` on Linked rows, and the live connection's snapshots send it on each Linked link, counted afresh every poll. app_rpt reports only the whole tree a node reaches (the card's "N linked"), so the count is that less every node the hub or repeater reaches another way: its other links, and the links of our own nodes beyond them. Two outside links that each have nodes behind them can't be told apart, so each counts both. Rows stored before this carry no count and read as before.
- **Repeater tiles:** a repeater in no hub that dialed an outside node itself, such as a net, reads "On 1983 N0NET" (the node and its callsign) in the tile's usual colour instead of a red "Not in a hub". With neither a hub nor a Linked node, "Not in a hub" stays red. Its card, when shown, says the same.
- **Via cells:** the Via column's cells drop "in" and "via", so they read "Hub", "Event 1" or "Valley · Valley Hub".
- **Who sees it:** everyone who sees Last heard and the tiles, including people who aren't logged in with `public = limited`: the count is live activity, like the card's own "N linked".
- **Turn it on:** give nodes a `role` in `nodes.ini`. A site with no roles has no Linked class, so it sees no change. There is no setting.
- **Hub demo:** Event 1's net (1983) has 12 nodes behind it. For 40 seconds in every three minutes, Canyon Point leaves the hub for a statewide net it dialed (1986, with 40 behind it), so its tile reads "On 1986 N0SWN" and the net's overs show "1986 (+40 linked)".

## Repeater tile figures and menu

During a long net a repeater transmits for hours, but its tile's "talk" counted only its own receiver, so a repeater carrying the net looked idle. The tile's one-line summary also wrapped mid-item, a long name wrapped away from its number, and Move and Disconnect were always on show.

- **Figures:** each repeater tile shows today's figures in a small grid, one per line: **Overs** (key-ups longer than a kerchunk), **Kerchunks**, **RX time** (how long its own receiver was keyed by RF, the talk time; its own receiver only) and **TX time** (how long its transmitter was keyed for any reason: repeating, network audio, IDs). TX time is the repeater's air time, which the Stats page also calls **TX time** on a site with node roles (**Air time** without roles; RX time is **Talk time** there): app_rpt's own `TxTimeToday` (see [Air time from app_rpt](#air-time-from-app_rpt)), saved and sent about once a minute, so it can trail RX time for up to a minute. Hover a label for what it counts.
- **Name and number:** the label and its tag sit on one line and the node number on the next, and every tile in the strip is as tall as the tallest, so the strip reads evenly.
- **Menu:** Move (Add for a repeater with `exclusive = no`) and Disconnect move into a **⋯** menu in the tile's header, for the same people as before: operators who may control the repeater, and admins. A click outside the menu or Escape closes it. A question such as "Disconnect Ridge Hill? It will be in no hub." still shows on the tile.
- **Startup data:** the page's startup data (`GET /api/bootstrap`) now carries `today`, the same counters as the live connection's `today` message, so the tiles show their figures at once. With `public = none` it is left out until you log in. Under `public = limited` it goes to everyone, like the live connection's: the figures are the network's activity.
- **Turn it on:** give nodes a `role` in `nodes.ini`. These changes reach every site with node roles, with no setting (see [ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md), "Exceptions"). A site with no roles has no tiles and sees no change, and its startup data carries no `today`.
- **Hub demo:** each repeater's tile shows the four figures, and TX time grows as the demo's repeaters transmit.

## Closing popups (general fix)

Popups used to close only through a button at the bottom, which on a long one (Stats, Connections, Admin) meant scrolling down to find it, and a click outside did nothing. Every popup now closes the same way.

- **✕, Escape, or a click outside:** every popup (Log in, Settings' Theme, Display and Alerts, Password, Users, System, Admin, Announce, Schedule, Who can connect, DVSwitch, Stats, Connections, the Move and Add picker, and command results) has a ✕ in its top right corner, which stays in view as a long popup scrolls. The Close, Done and Cancel buttons that only closed the popup are gone; buttons that do something else stay (Show everything, Test, Refresh, Cancel edit, and Watch first on the first-run screen). Escape also closes an open dropdown menu (Settings, your account menu, a hub card's More, the health pill and tile dots), which already closed on a click outside.
- **Unsaved input:** a popup where you have typed something that isn't saved (a login, a new user, an announcement's text, a theme's name, a schedule entry, an edited config file in Admin) ignores a click outside, so a stray click doesn't lose it. ✕ and Escape still close it, and Admin still asks before throwing away an edited file, now for Escape too (a second Escape straight after closes it without asking: browsers don't let a page refuse that one). Search boxes and choices don't count, and Alerts keeps its click outside because it saves as it closes.
- **Keyboard:** the ✕ is a button you can reach with Tab (Shift+Tab from a popup's first field). A popup still opens with its first field focused, and when it closes, focus goes back to what opened it: the button, or for a menu item, the menu's button.
- **Turn it on:** nothing to set. This is a general fix (see [ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md), "Exceptions"), so it reaches every site, with or without node roles.

## Nets

A net on a hub never has 5 minutes of quiet, so it counted as one QSO lasting hours ("3 QSOs · 417 overs · 3:18:16 talk"). A QSO lasting `net_minutes` or more (30 by default) now counts as a **net**, apart from the QSOs.

- **Where:** hub cards read "Today 2 QSOs · 1 net · 417 overs · 3:18:16 talk", the net part showing once there is a net, with a hover note saying what a net is. The Stats page gives each hub its nets beside the QSOs, nets by day under QSOs by day, and each repeater the nets it took part in under its QSOs. The repeater tiles show no QSOs, so they show no nets. The QSO count, the longest and the average QSO leave nets out, so the figures agree everywhere.
- **How:** the daily totals keep each QSO's length (`qso_lengths` in `totals.db`), for the hub and each repeater that took part. Nets are told from QSOs when the counts are read, so a new `net_minutes` applies to past days too. Days counted before this kept no lengths, so their QSOs stay QSOs, and [import-archive](import-archive.md) doesn't import QSOs, until `import-archive --recount` counts those days again from Last heard. `import-archive --rename` moves the lengths with the rest.
- **Data:** the daily totals, `/api/totals`, the Stats page and today's counters (`today` in the startup data and on the live connection) give hubs `nets` and `net_seconds`, and repeaters `nets`; `today` and the Stats page also send `net_minutes`. Someone who isn't logged in gets them too under `public = limited`, like the QSOs.
- **Turn it on:** give nodes a `role` in `nodes.ini`; nets, like QSOs, need hubs. A site with no roles has no QSOs, so it sees no change, with or without the Stats page. This reaches every site with hubs (see [ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md), "Exceptions").
- **Settings** in `[history]`: `net_minutes` (default 30; fractions allowed). A value that isn't a positive number logs a warning and keeps the default. See [Last heard: Nets](last-heard.md#nets).
- **Hub demo:** sets `net_minutes = 0.65` (39 s), since its QSOs last 34 to 44 s, so the longest of them show as nets.

## Find & favorites drawer

During a net Last heard is the panel people watch, but Find a node and Favorites, which are wider and longer, took most of the right column under it.

- **Last heard gets the column:** on a site with node roles, Last heard (with Voters below it, when there are any) has the right column to itself, as tall as the page beside it. How many rows it lists is **Display**'s Last heard rows, which defaults to filling the column (see [Last heard fills its column](#last-heard-fills-its-column)). With Last heard hidden or its log off, and no voters, the column goes and the hub cards take the width.
- **The drawer:** Find a node and Favorites move into a drawer that slides in from the right, opened by the **Find & favorites** button in the header. It works like every other popup (see [Closing popups](#closing-popups-general-fix)): ✕, Escape or a click outside closes it, and focus goes back to the button. While it's open the page behind waits, as it does for any popup; commands sent from it report in their usual popup on top. Closing it with ✕ or a click outside loses nothing: a search or a half-typed favorite is still there when it opens again, so a click outside closes it even with something typed. Escape in a search with text clears the search, as it does outside the drawer, and the next Escape closes the drawer. On a phone it fills the screen.
- **No busy dot:** the button carried a red dot while a favorite was busy. Since [Favorites checked only while shown](#favorites-checked-only-while-shown-general-fix), nothing is fetched while the drawer is shut (unless an Add or Move picker [shows favorites](#favorites-on-sites-with-roles)), so the dot is gone.
- **Who sees it:** the same people who saw the two panels: operators and admins. Viewers and people who aren't logged in get no button, under any `public` setting, and the page receives nothing it didn't before. **Display** still hides either panel; hiding both hides the button.
- **Turn it on:** give nodes a `role` in `nodes.ini`; there is no setting. A site with no roles keeps today's right column.
- **Hub demo:** log in as an operator or admin and the header shows **Find & favorites**; open it and the demo's favorites fill in their activity within seconds.

## Accessibility pass (general fix)

An audit against WCAG 2.2 AA found controls the keyboard couldn't reach, a screen reader reading timers nonstop, a few colours below contrast, and a stock page wider than a phone. These fixes reach every site.

- **Keyboard:** for an operator, a node you can click into Target (a node card's link rows, hub card rows, Last heard, Find a node and Favorites) is a button, so Tab reaches it and Enter puts it in Target. Double-click to connect or disconnect stays mouse-only; from the keyboard, use the control bar's Connect and Disconnect once the node is in Target. Favorites' column headers are buttons too, and the sorted one tells a screen reader its order. Someone who can't control a node sees plain text as before.
- **Screen readers:** the node cards are no longer a live region, so their timers aren't read out every second; results and alerts still come through the toasts. On a site with node roles, the repeater tiles sit under a "Repeaters" heading only a screen reader hears.
- **Focus:** every control the keyboard reaches shows a ring in the theme's accent colour.
- **Size and contrast:** tags (Club, Partner, kerchunk, app, site tags) and the stats and map links are at least 11 px, and each link is a 24 px target. On a touch screen the node buttons and the status pill are taller. A transmitting row's amber tint is lighter, so its text reads at 5:1, and the key's Favorite activity label is mixed toward the text colour. Upstream's built-in themes were left unchanged here; they were reworked later (see [Reworked built-in themes](#reworked-built-in-themes-general-fix)).
- **Phone width:** under 980 px a full node card's table (stock sites' seven columns) scrolls inside the card instead of widening the whole page. Sites with node roles already did this.
- **Turn it on:** nothing to set. This is a general fix (see [ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md), "Exceptions"), so it reaches every site, with or without node roles.

## Last heard fills its column

With node roles, Last heard has the right column to itself, as tall as the hub cards beside it, but it still listed 5 rows by default, leaving most of the column empty.

- **What changes:** **Display**'s Last heard rows has a new choice, **Fit the column**, the default on a site with node roles. It lists as many whole rows as fit (up to 50), and fits again as hub cards gain or lose rows or the window is resized. The column takes its height from the hub cards, so a long Last heard no longer makes the page taller. Beside a short page (few hub cards, or few rows in them) the columns still run down to the color key at the bottom of the window, so Last heard isn't cut short with empty window below it; it fits again when the window is resized. On a phone, where Last heard sits below the hub cards, Fit shows 10 rows. A browser that already chose 10, 25 or 50 keeps its choice. One that has 5 gets Fit, since older pages saved 5 whenever any Display setting changed, so an earlier 5 can't be told from the old default; choose 5 again to keep it.
- **Turn it on:** give nodes a `role` in `nodes.ini`. This reaches every site with node roles, with no setting (see [ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md), "Exceptions"). A site with no roles keeps 5 rows and isn't offered Fit.
- **Hub demo:** Last heard runs down to the bottom of the last hub card, or to the key at the bottom of a taller window.

## Repeater frequency and tone

A site could only show a repeater's frequency by putting it in the label, and two repeaters on one hill with the same label couldn't be told apart. Nothing on the page showed a repeater's PL tone.

- **Where it shows:** on the repeater's tile, the frequency as written and then the tone on a line of their own, with the node number on the next line:
  ```
  Valley [VRA]
  146.940 · PL 123.0
  1996
  ```
  MHz is implied. A CTCSS tone shows as "PL 100.0", a DCS code as "DCS 023". Neither is cut short to fit the number; on a narrow tile the line wraps. Hub rows add them after the name ("`VRA` 1996 · **Valley** · 146.940 · PL 123.0"). Last heard adds the frequency alone after the name of a repeater's own rows ("`HDC` 1990 · **Ridge Hill** 147.300 `RF in`"), in the tile's quieter mono style, and so does a hub card's "On the air" line, so members who name repeaters by frequency can tell two on one hill apart. Connections and Stats don't show them. A tile with neither shows just its number, as before.
- **Who sees it:** everyone who sees the label, including people who aren't logged in under `public = limited`. The startup data carries `frequency` on each node, and `tone` only on a node that has one ("100.0" or "D023").
- **Turn it on:** on a node in `nodes.ini` (in its stanza, or its own section under `multinodes`):
  - `frequency = <text>`, up to 16 characters; a longer value is ignored with a warning.
  - `tone = <tone>`: a CTCSS tone in hertz with at most one decimal place, 67.0 to 254.1, or a DCS code, `D` and three octal digits. Anything else is ignored with a warning.

  A node without them, and a site with no roles, see no change. See [Configuration](configuration.md#node-roles-labels-and-operators).
- **Hub demo:** Ridge Hill, Mesa Peak and the partner's Valley carry made-up frequencies, and Ridge Hill and Valley made-up tones; Canyon Point has neither.

## Graphite palette, AA in every theme (general fix)

Every site gets a new stock look and built-in themes that pass WCAG AA (see [ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md), "Exceptions").

- **Stock Dark:** near-neutral graphite instead of navy, a pale steel accent instead of teal, and no glow behind the page. Panels, cards and tiles are flat with a 1 px border; only menus, toasts and sheets cast a shadow. Lamps, pills and node buttons are squared off. Settings and the account menu are outlined like the header's other buttons.
- **Status colors:** amber is the one loud color and means on the air. A hub's "On the air" line uses it too (it was network blue while the talker's row was amber). Telemetry and playback share one color, and favorite activity is magenta in every theme, so it isn't read as an error.
- **Warnings** get their own theme color (**Warnings** in the theme editor), used by the header pill, the health dots, the RX meter and the system dialog's usage bars. These had a fixed yellow that no theme could change. The header pill shows a warning or a problem as an outline in its color instead of a filled alarm.
- **Every built-in theme meets AA:** Light, Blue, Green, Seafoam and Neon purple kept their look at first, with the status colors that failed made lighter or darker (they were later reworked, below). Text on a red button or badge is near-black or white, whichever reads better (white on the stock red was 3.5:1). The tests check every built-in theme.
- **Type:** the page uses the platform's own interface font (`system-ui`) before Segoe UI. Node numbers and frequencies on the repeater tiles, today's figures, and Last heard's times and lengths use the monospace font.
- **Settings:** none. A custom theme saved before this keeps its colors; its missing warning color is filled in.

## Reworked built-in themes (general fix)

Every site gets new colors in the built-in themes other than Dark (see [ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md), "Exceptions"). Each keeps its id and name, so a browser that picked one keeps it, and each still meets WCAG AA, which the tests check.

- **Light:** GitHub Primer's light theme as published in `@primer/primitives`: white panels on `#f6f8fa`, `#d1d9e0` borders, `#1f2328` text, `#59636e` secondary text and a `#0969da` accent, with Primer's success, danger and disabled colors. The other status colors are steps of Primer's color scales, dark enough to read on their tinted banners: burnt orange on the air, deep cyan for network, violet for telemetry and playback.
- **Daylight:** for a phone in direct sun. Black text on white panels over a light grey page, firm grey borders, secondary text at 11:1, every status color at 7:1 or better, black buttons, and one deep cobalt for everything on the air.
- **Blue:** a night console. Deep navy panels, ice-blue buttons, and the stock status hues lifted for the blue ground.
- **Green:** a phosphor terminal. Green-black glass, pale phosphor text and visible panel edges, with amber on the air as on an amber screen.
- **Seafoam:** coastal light. Sea-glass mist behind white panels, deep sea-green buttons, and ink-dark status colors.
- **Neon purple:** synthwave. Violet-black with violet panel edges, cyan buttons, sunset orange on the air and hot pink for favorite activity.
- **Settings:** none. Custom themes keep their colors.

## ISP short names

DB-IP names each network by its owner's formal name, so the page showed "CenturyLink Communicati…" and "Space Exploration Techn…", cut mid-word.

- **What changes:** wherever the page shows a session's ISP (hub rows, repeater tiles, Last heard's app users, and the Connections page's ISP column), it shows a short name, with the full name on hover: "CenturyLink", "Starlink", "TDS Telecom". A site's own names come first, then a built-in list of national providers, then the full name without its trailing corporate words ("Inc", "LLC", "Communications"). A short name still too long for a card is cut at a word. The stored session, the CSV and a search by ISP keep the full name.
- **Who sees it:** the same people who see ISPs: admins, and operators for their nodes' sessions. `GET /api/isps` sends each ISP as `{"name", "short"}`, and `GET /api/sessions` adds `isp_short` only beside an `isp` it already sends. Nothing new reaches viewers or anyone not logged in.
- **Turn it on:** nothing to do; it applies wherever ISPs show (connection history on, with the ISP database). A site with no roles sees it in Last heard and on the Connections page, the only places it has ISPs. The national names and the trimming are built in; there is no switch to turn them off.
- **Settings** in `[sessions]`: `isp_names`, one indented `Full name = Short name` line each (default none). See [Connection history: Short names](connection-history.md#short-names).

## Callsign names

App users and node owners showed as bare callsigns, with no name or place.

- **What changes:** with the setting on, an app user's name and place from the FCC's licence data show on a second line under its callsign ("Jane Q Doe, Ridge Town UT") in hub rows, node cards and Last heard, and a node's owner shows on hover, from the callsign in its directory entry. Non-US and unknown calls show nothing.
- **How:** the server looks up the callsigns it sees on links and in Last heard at callook.info, one request at a time and at least 2 seconds apart, and keeps each answer, "not found" included, 30 days in `callsigns.db`. A failed lookup logs a warning and shows nothing. Names reach the page over the live connection as they arrive, so a lookup never holds up a page load; they never ride the startup data, the snapshots or Last heard. Demo mode reads the cache only.
- **Who sees it:** everyone who may watch, except someone who isn't logged in with `public = limited`, who gets no names at all.
- **Turn it on:** `callsign_lookup = callook` in `[database]`. Off by default, since it fetches from the internet ([ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md)). With it off nothing is asked, stored or sent, on a site with roles or without.
- **Settings:** `callsign_lookup` in `[database]`. See [Configuration: Callsign names](configuration.md#callsign-names).

## Network map

The node card's link map draws one node's direct links, and AllStarLink's bubble chart, which shows the whole tree, is an image on another site. The network map is the dashboard's own bubble map of your nodes and their links, live.

- **What it shows:** your hubs and repeaters (or, on a site with no roles, your nodes), each node linked to them, and app users as small dots beside the node they're on. Hubs are the largest bubbles; outside nodes are small, with their callsign under the number. A link still connecting is dotted. A monitor link, where one end only listens, has an arrowhead at the end that listens.
- **Who is talking:** the talker's bubble glows in the Transmitting colour, and dashes run along every link the audio crosses, from its source outward: back through the hub it came in on and out to everything that hub carries it to. The line above the map names the talker ("On the air: Ridge Hill RF in"). With reduced motion turned on in the browser or the system, the path is a solid line and the glow a steady ring; nothing moves.
- **Opening it:** the map is a **Network map** section of the page, right after the hub cards (after the node cards on a site without hubs): click its heading to open or close it in place ([Network map as a section of the page](#network-map-as-a-section-of-the-page)). It opens on the whole network, centred on the hub with the most links. **Network map** in a hub card's **More** menu, or a repeater tile's **⋯** menu, opens the section, scrolls to it and centres that node; people who can't control the node get the menu too, with **Network map** (and, on our own repeaters' tiles, [AllStarLink's pages](#isp-in-parentheses-no-links-on-our-repeaters-rows)).
- **Labels:** each bubble's label sits beside, above or below it, clear of its own glow and ring, of the other bubbles and labels and of the map's edges. Where those spots are taken, as on a phone's narrow map, it goes at a corner or further out, nearest first; a label placed away from its bubble gets a thin dashed line to it, so it isn't read as a neighbour's. That line keeps off the links where it can, so it isn't taken for one.
- **A bubble:** click or tap one (or Tab to it and press Enter) for its name, callsign, description, frequency, its links and its **stats** and **map** links to AllStarLink; **Centre here** redraws the map around it. Its PL tone shows there too where the dashboard knows one.
- **Live:** the server builds the map from the snapshots it already polls and sends it on the live connection, only to pages with the map open in a visible tab, and only when it changes. While such a page is open, every node of yours is polled, watched or not.
- **Who sees it:** everyone who may watch the network, including people who aren't logged in under `public = limited`: the map holds what the hub table shows (links, their classes and modes, who is keyed) and nothing it hides (addresses, host figures). With `public = none`, nobody until they log in.
- **Turn it on:** `network_map = local` in `[site]`, or `asl` to add the network beyond your links from AllStarLink's stats ([below](#network-map-far-rings)). With `no` (the default) the page has no map section or menu item, and node cards keep the link map as before.
- **Hub demo:** the map is on, so the scripted links, moves and talkers show on it.

## Network map: far rings

The network map shows your nodes and what is linked to them. With `network_map = asl` it also shows the network beyond, from AllStarLink's stats, the way AllStarLink's own bubble chart does.

- **What it shows:** two rings past your nodes at first: the nodes linked to yours, and the nodes linked to those. They are drawn dimmer and smaller than the live part, with thinner lines, and the line above the map says how old AllStarLink's stats are ("Beyond our links: AllStarLink stats as of 2:31:05 PM", the oldest on the map: when a node posted them where the stats say, else when the dashboard read them). Click a far bubble for its description, its links and the time of its stats.
- **"+N":** a node whose stats list links beyond the map has a small **+N** beside it. Click it, or **Show N more links** under the map with the node selected, to draw that branch; its nodes are read in turn. Up to 8 branches stay open, for everyone looking (there is one map); a ninth closes the oldest, and all of them close when the last page closes the map or its tab goes to the background. Each page's clicks count one a second at most.
- **Not live:** a far node's keyed flag comes from its stats, which nodes post about once a minute (and posting is optional), so it is a dotted ring in the Transmitting colour, with no glow and no moving dashes. Stats posted more than 5 minutes before they were read show no keyed ring at all. Your own nodes and their links always come from your own polls, never from the stats, and the talker and the audio's path are drawn only from them. The stats' link letters aren't documented: `T` is taken as transceive, `R` as listen only (an arrowhead at the node that reported it), `C` as connecting, and anything else as a plain link.
- **Size:** the map stops at 80 nodes. Past that the line above it says the map is full and links to AllStarLink's chart for the hub; a full map's **+N** says so too.
- **Budget:** the server asks for one node at a time, at least 3 seconds apart (20 a minute; AllStarLink allows 30 a minute per address). Each request also waits its turn with the favorites' stats, which use the same allowance, and a 429 from AllStarLink pauses both for its `Retry-After`. It asks only while some page has the map open in a visible tab, and keeps each answer 2 minutes (10 for a node AllStarLink has no stats for) in one cache every page shares. A click never asks for anything itself: it only changes what is drawn, and the nodes drawn are asked for within the same budget, so a visitor can't cause more requests than anyone else. Private nodes (below 2000) and EchoLink nodes are never asked for, and the far rings leave them out. A failed request logs a warning and pauses the crawl a minute; the map keeps what it last had.
- **Who sees it:** the same people as the map. The far rings are AllStarLink's public data: node numbers, your node directory's descriptions, link modes and the keyed flag, with none of the stats' server details. Under `public = limited` people who aren't logged in get them and may click **+N** too, since a click spends nothing beyond the shared budget.
- **Turn it on:** `network_map = asl` in `[site]`. Off by default, since it fetches from the internet ([ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md)). Demo mode never asks AllStarLink, so the demos draw `asl` the same as `local`.

## Tones from AllStarLink's directory

Hub rows for other people's nodes showed no PL tone, and a repeater had to have its tone typed into `nodes.ini`.

- **What changes:** with the setting on, every node AllStarLink's directory lists gets its tone: hub rows for outside nodes add it after the description ("`Member` 1981 · N0OUT Home station Elsewhere · PL 88.5"), the [network map](#network-map) shows it when you click an outside node's bubble, and our own tiles and hub rows without a `tone` in `nodes.ini` show the directory's. A `tone` in `nodes.ini` wins.
- **How:** the server downloads AllStarLink's `mapData` (about 800 KB) once a day into `asl-mapdata.tsv` in the data folder, and reads it again after a restart rather than asking. Only its own background loop asks, never a visitor. A failed download logs a warning, keeps the last copy and is tried again an hour later. Demo mode reads the copy only. The page gets only the tones of the nodes it shows: `tone` on our own nodes in the startup data, `tone` on each link of the live connection's snapshots, and `tone` on the network map's outside nodes.
- **Who sees it:** everyone who may watch, `public = limited` included, like the frequency.
- **Turn it on:** `tones = asl` in `[database]`, next to the node directory's settings. Off by default, since it fetches from the internet ([ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md)). With it off nothing is fetched, stored or sent, on a site with roles or without. A site with no roles shows them on its node cards' link rows, after each description, and on the network map when it is on.
- **Settings:** `tones` in `[database]`. See [Configuration: Tones from AllStarLink's directory](configuration.md#tones-from-allstarlinks-directory).

## Colour with meaning on tags and rows

Every tag on a hub network was the same grey outline, and the key's colours showed almost only on a key-up's lamps, so the key explained little. On a site with node roles the tags and rows now use colours that mean something.

- **RF in and app:** the `RF in` tag takes the Local colour and the `app` tag the Network colour, in Last heard, hub rows and the hub's "On the air" line. Kerchunk tags stay muted.
- **Link classes:** Club, Member, Partner, Linked and Visitor tags each get a quiet colour of their own: the colour as text, a faint fill and a half-strength border. Every theme has the five colours (teal, indigo, copper, olive and stone), quieter than the status colours, which stay for what's live. On a talking row and the "On the air" line the fill goes, so the tag still reads on their amber.
- **Favorite rows:** in Last heard and the hub table, a row for a node in the Favorites list has a faint tint and its name in the Favorite activity colour. A talking row stays amber. Favorites come only to people the site sends them to, so someone who isn't logged in with `public = limited` sees none.
- **Site tags:** `site_tag_colors` fills a site tag (the site's own `site_tag` or a partner's `operator` tag) with a colour, in black or white ink, whichever reads better on it, so any colour reads in every theme. A tag without a colour stays neutral.
- **Themes:** the class colours are in the Theme editor under **Link classes**, shown only on sites with node roles. Every built-in theme meets WCAG AA for them on every tint they sit on, and Daylight 7:1 on panels and the page, which the tests check. A custom theme saved before they existed gets the stock ones, or darker ones on a light background.
- **Who sees it:** everyone, as the tags themselves, including people who aren't logged in under `public = limited`, who get a partner's colour as well as the site tag's.
- **Turn it on:** give nodes a `role` in `nodes.ini`; the tag and row colours have no setting. For site tag colours, `site_tag_colors = TAG:#rrggbb, ...` in `[site]` (`#rgb` works too); a bad entry is skipped with a warning in the log. A site with no roles sees no change, with or without the setting.
- **Hub demo:** its site tag `HDC` is coloured and the partner's `VRA` is not, so both show.

## Grouped key with an explainer

The key at the foot of the page listed seven colours in one small line, and nothing said where each one shows. On a site with node roles it is now grouped, larger, and explains itself.

- **Groups:** **Activity** holds the status colours (Local, Network, Telemetry, Playback, Favorite activity, Connected, Transmitting). **Links** holds the tags as the page draws them: `RF in`, `app`, and the link classes (Club, Partner, Linked, Member, Visitor). Club and Partner show the tag that stands for each on this site ("`HDC` = `Club`", "`VRA` = `Partner`"), and their entries note the colour the site gave that tag in `site_tag_colors`, if it gave one; a tag shows once, never in an entry of its own. Hub rows and Last heard show that tag in place of the class ([Tags first](#tags-first-in-hub-rows-and-last-heard)).
- **Explainer:** clicking an item, or the **?** beside "Key", opens a popup with a sample of each colour and a line on where it shows: a tile's lamps for Local, Network, Telemetry and Playback, a Last heard row for Favorite activity and Transmitting (with a hub's on-the-air line), a linked node for Connected, and each tag. Telemetry and Playback show only on a tile's TX lamp and a full node card's TX line; Last heard has no rows for them, and the explainer says so. The samples use the page's own styles, so they follow the theme. An item opens the popup at its own entry.
- **Keyboard:** each item is a button. Enter or Space opens the explainer, and Escape, ✕ or a click outside closes it, with focus back on the item ([Closing popups](#closing-popups-general-fix)).
- **Who sees it:** everyone, as the key itself, including people who aren't logged in under `public = limited`: a partner's tag with a colour is in their key too.
- **Turn it on:** give nodes a `role` in `nodes.ini`; there's no setting. **Settings**, then **Display**, then **Color key** still hides it. A site with no roles keeps the one-line key, unchanged.

## Site themes (general fix)

A site had one stored theme, the site default, and a custom theme existed only there or in one browser's own list. When an admin made another theme the default, a custom theme that was only the default vanished from every browser's Theme menu. The site now keeps a list of custom themes on the server, beside the default.

- **Theme menu:** every visitor's lists the site's themes after the built-in ones, including people who aren't logged in under any `public` value (the site default already reaches them). Anyone can pick one in their own browser, and the pick survives a rename.
- **Admins:** **Add to site** on a browser's own custom theme, **Import a theme file to the site**, and **Rename** and **Remove** on each site theme. Making a browser's custom theme the default adds it to the list. Making another theme the default, built-in or not, leaves the list alone. Removing the default asks first, then puts the stock theme back as the default. Each change is in the action log (`add site theme`, `rename site theme`, `remove site theme`).
- **Upgrade:** a custom theme that is the site default today becomes the list's first entry, so nothing is lost. A default written straight into `smelite.db` (`AuthStore.set_setting("theme", ...)`) is kept the same way. Beside a full list it isn't listed, and changing the default is refused until a theme is removed to make room.
- **Limits:** at most 20 themes; each is cleaned like the site default (colors as `#rrggbb`, a name of up to 40 characters, a plain font family name). The startup data carries each one's key, name, colors and font, and nothing else.
- **Turn it on:** nothing to set. This is a general fix (see [ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md), "Exceptions"): admins on every site see the Site themes heading. A site whose admin adds no theme, and whose default isn't a custom theme, sees no change otherwise. See [Themes](themes.md#site-themes).
- **Settings:** none. The list is the `site_themes` setting in `smelite.db`, in the users group of a [settings backup](backup.md).

## Expired logins (general fix)

A login lasts 12 hours. Before, an open page kept showing the user's name and controls after that, and an action only answered "operator required" until the page was reloaded. Now the page notices and says so.

- **When it notices:** when an action is refused as not logged in while the page shows someone logged in, and at the moment the login runs out, with no action needed. Either way the page first asks the server, so an action refused for a viewer's or a limited operator's role still shows its usual message.
- **What happens:** the page reloads into the logged-out view, as a reload by hand would, and opens the login dialog with "Your login has expired. Log in again." With `public = none` that is the login screen, also when the live connection drops after the login has run out. After logging in again you can retry; nothing is sent again by itself.
- **Unsaved work:** a reload would skip a dialog's "discard your changes?" question, so while an open dialog holds unsaved work (an Admin file edit, announcement text, any typed field), the page doesn't reload yet. The dialog says the login has expired and stays as it is, so you can copy what you want to keep. An action tried meanwhile, such as Save, fails with "Your login has expired. Log in again." Once the dialog closes (✕, Escape or its own buttons, which still ask before discarding), the page reloads as above. The same holds with `public = none`.
- **Startup data:** a logged-in user's startup data carries `login_expires`, when their own login runs out (Unix seconds). Someone who isn't logged in gets nothing new under any `public` value.
- **Turn it on:** nothing to set. This is a general fix (see [ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md), "Exceptions"), so it reaches every site, with or without node roles. Someone whose login is still valid sees no change.

## Tags first in hub rows and Last heard

Our own nodes and outside nodes were written in opposite orders: a hub row read "Ridge Hill HDC · 1990 · 147.300 stats map Club" for one of our repeaters, and "1981 · N0OUT Home station Elsewhere stats map Member" for an outside node, so the tags saying whose node it is and how it's linked landed somewhere different on every row. Last heard did the same.

- **What changes:** every row in a hub card and every From cell in Last heard reads in one order:
  1. who it is: the site or partner tag (`HDC`, `VRA`), or the link class (`Club`, `Partner`, `Linked`, `Member`, `Visitor`). A site or partner tag already says the node is Club or Partner, so that class is left out beside it; Linked, Member and Visitor always show. A site with roles but no `site_tag` still shows Club on its own nodes;
  2. the node number (an app user has none: its callsign is its name);
  3. the name, still the strong text for our own nodes: their label, or an outside node's callsign and description, with the [callsign name](#callsign-names) as before (a second line for app users, on hover for owners);
  4. the rest: frequency and tone, the description, the ISP in parentheses, the **stats** and **map** links (none on our own repeaters' hub rows), a link note such as `monitor` (see [ISP in parentheses, no links on our repeaters' rows](#isp-in-parentheses-no-links-on-our-repeaters-rows));
  5. how the audio came in: `RF in` on a repeater's own receiver, `app` for an app user.

  For example, with the hub demo's made-up nodes:
  ```
  [HDC] 1990 · Ridge Hill · 147.300 · PL 100.0
  [VRA] 1996 · Valley · 146.940 · PL 123.0
  [Member] 1981 · N0OUT Home station Elsewhere
  [Member] N0APP [app]
  ```
  and in Last heard "`HDC` 1990 · **Ridge Hill** 147.300 `RF in`" and "`Linked` 1983 (+12 linked) · N0NET Event net control". A Linked node's count stays right after its number. The tags keep their [colours](#colour-with-meaning-on-tags-and-rows). The key keeps Club and Partner, each with the tag that stands for it on this site ("`HDC` = `Club`", "`VRA` = `Partner`"), and its explainer draws its Last heard sample with the same code, so it reads the same way.
- **Earlier:** when this first landed, a row showed both tags ("`HDC` `Club` 1990 · Ridge Hill") and an app user's tag came first ("`app` `Member` N0APP").
- **Not changed:** repeater tiles, hub card titles, the "On the air" line, node cards and the pickers keep the label first.
- **Who sees it:** everyone who sees the hub cards and Last heard, including people who aren't logged in under `public = limited`.
- **Turn it on:** give nodes a `role` in `nodes.ini`. This reaches every site with node roles, with no setting (see [ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md), "Exceptions"). A site with no roles has no hub cards and keeps its Last heard columns, so it sees no change.

## Labelled node buttons

The buttons above the tiles, which pick the nodes the page shows, named each node by its label alone, so two repeaters with the same site name, ours and a partner's, had buttons that looked the same.

- **What changes:** a repeater's button (`role = repeater`) reads like its rows: its site or partner tag, in its [colour](#colour-with-meaning-on-tags-and-rows), its label, then its frequency if it has one. With the hub demo's made-up nodes, "`HDC` Ridge Hill 147.300" and "`VRA` Valley 146.940". On a phone the buttons wrap whole onto the next line; only a label too long for the screen wraps inside its button.
- **Shown or not:** a shown button still has the accent border and the text colour, and on a site with such buttons it is also filled with a tint of the accent, since the tags keep their fill either way. The frequency takes the button's text colour.
- **Not changed:** hubs and menu groups keep their label alone, the buttons keep their order (the `nodes.ini` order), and a click shows and hides nodes as before.
- **Who sees it:** everyone who sees the page, including people who aren't logged in under `public = limited`. The tags and frequencies were already public, so nobody receives anything new.
- **Turn it on:** give nodes a `role` in `nodes.ini`; a repeater needs a `label`, and a `frequency` to show one. This reaches every site with node roles, with no setting (see [ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md), "Exceptions"). A site with no roles sees no change.

## Network map as a section of the page

The [network map](#network-map) was a popup behind a header button, which covered the page you were watching, and a page kept counting as a viewer for as long as the popup stayed open, even in a tab nobody was looking at.

- **What changes:** the map is a **Network map** section right after the hub cards, above any node card shown below them (after the node cards on a site without hubs), closed at first. Click its heading to open or close it in place; each browser remembers the choice, so the map is open again after a reload. The header's **Network map** button and the popup are gone. **Network map** in a hub card's **More** menu or a repeater tile's **⋯** menu opens the section, scrolls to it and centres that node. On a phone it takes the column's full width and is taller than it is wide, so the groups stack.
- **Only while someone looks:** the page tells the server the map is open only while the section is open and its tab is visible. A tab sent to the background, or a closed section, stops counting, so the polling the map adds and the far rings' requests to AllStarLink ([Network map: far rings](#network-map-far-rings)) stop when nobody is looking. Back in front, the page gets the map as it is now. With far rings, a map nobody was looking at starts again from two rings, with its **+N** branches closed, as after closing it.
- **Who sees it:** the same people as before: everyone who may watch the network, people who aren't logged in under `public = limited` included; with `public = none`, nobody until they log in.
- **Turn it on:** `network_map = local` or `asl` in `[site]`, as before. With `no` (the default) nothing changes, on a site with roles or without.

## Favorites checked only while shown (general fix)

The server asked AllStarLink's stats service about every favorite, one request about every 2.2 seconds, from start-up, whether or not anyone had a page open. Now it asks only while someone is looking at the favorites.

- **Showing favorites:** each page tells the server over its live connection whether it shows favorites, when that changes and again after it reconnects. On a site with node roles, a page shows them while its [Find & favorites](#find--favorites-drawer) drawer is open, or an Add or Move picker that lists favorites ([with their activity](#favorites-on-sites-with-roles)); on a site without roles, while an operator's page shows the Favorites panel (not hidden in **Display**). In both cases only while its browser tab is in front: a tab in the background, or a minimised window, doesn't count.
- **The requests:** the favorites loop runs only while at least one connected page shows favorites. It starts with the favorite it knows least recently, so an opened drawer catches up within seconds, one favorite per request. It stops when the last such page hides them, goes to the background or closes. Requests are paced as before (`[stats] min_gap_seconds`), and `[stats] enabled = no` still turns them off entirely.
- **Busy dot:** the Find & favorites button's busy dot is gone, since nothing feeds it while the drawer is shut.
- **Who counts:** operators and admins, the only people whose page shows favorites. The server checks this too, under every `public` value: a report from a viewer or from someone who isn't logged in is ignored, so not even a hand-written client can start the requests that way. What each of them is sent on the live connection is unchanged.
- **Turn it on:** nothing to set. This is a general fix (see [ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md), "Exceptions"), so it reaches every site, with or without node roles. Favorites show the last activity the server had when they open, then catch up. After a pause the transmit figures start afresh, so a favorite that was busy before the pause reads quiet until it is heard again, rather than busy for a few rounds.

## ISP in parentheses, no links on our repeaters' rows

A hub row's ISP was plain small text after the links ("1981 · N0OUT Home station Elsewhere stats map CenturyLink"), so it read as part of the description, and our own repeaters' hub rows carried **stats** and **map** links that nobody here needs.

- **What changes:** in hub rows and Last heard's From cells, the ISP sits in parentheses right after the description, before the links: "`Member` 1981 · N0OUT Home station Elsewhere (CenturyLink) stats map", and "`Member` N0APP (CenturyLink) `app`" for an app user. It is still small and muted, with the full name on hover, and a long short name is still cut at a word inside the parentheses. A hub row for one of our own repeaters (`role = repeater`, with the site tag) has no **stats** or **map** links: "`HDC` 1990 · Ridge Hill · 147.300 · PL 100.0 (CenturyLink)". They move to the repeater's tile, as **AllStarLink stats** and **AllStarLink map** in its **⋯** menu, opening in a new tab like the row links; they're named for AllStarLink so they don't read as the **Network map** item. A tile with no other menu items gets the menu for them.
- **Not changed:** partners' rows, outside nodes' rows, our hubs' rows and every Last heard row keep their links. A repeater tile in no hub keeps its ISP beside its "On <node>" line, without parentheses. On a site with roles but no `site_tag`, our repeaters' rows keep their links.
- **Who sees it:** the ISP goes to the same people as before (admins, and operators for their nodes' sessions), never to viewers or anyone who isn't logged in. The links move to the tile's menu for everyone who saw them, people who aren't logged in under `public = limited` included.
- **Turn it on:** give nodes a `role` in `nodes.ini`; the links go only with a `site_tag`. This reaches every site with node roles, with no setting (see [ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md), "Exceptions"). A site with no roles has no hub rows, and its Last heard keeps the ISP without parentheses after the links, so it sees no change.

## Names in columns in hub rows and Last heard

Every name started wherever its tags and number ended ("`HDC` 1990 · Ridge Hill", "`Member` 1981 · N0OUT Home station", "`Member` N0APP"), so a list was hard to scan.

- **What changes:** wider than 640 px, the rows of each hub card and Last heard's From cells sit in three columns: the tags, then the node number, right-aligned so its digits line up, then the name and everything after it, in the [order](#tags-first-in-hub-rows-and-last-heard) they had. Each column is as wide as its widest entry in that table, so every name in a list starts at one place. The dot between number and name goes, since the columns separate them. An app user has no number: their callsign starts in the name column. A Linked node's count stays right after its number, at the start of the name column ("1983 | (+12 linked) · N0NET Event net control").
- **Narrow Last heard:** where the name column would be narrower than 8 rem (128 px at the usual text size), as in Last heard beside the hub cards on most laptop and desktop windows (a full-width Last heard, below 981 px, or a very wide window keeps the columns), each name starts a line of its own under its tags and number instead, so names still start at one place and don't break up word by word.
- **Not changed:** the Connected, Last talked and ✕ columns, Last heard's Via and Length, and the key's sample rows are unchanged. On a phone (640 px and narrower) a row stacks instead (see [Stacked rows on phones](#stacked-rows-on-phones-in-hub-rows-and-last-heard)).
- **Who sees it:** everyone who sees the hub cards and Last heard, including people who aren't logged in under `public = limited`.
- **Turn it on:** give nodes a `role` in `nodes.ini`. This reaches every site with node roles, with no setting (see [ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md), "Exceptions"). A site with no roles has no hub cards and keeps its Last heard columns, so it sees no change.

## Stacked rows on phones in hub rows and Last heard

On a phone a hub row or a Last heard row ran its tags, number, name and the rest on as one line, wrapped wherever the narrow column ran out: tags on a line of their own, gaps around the number, and a name split across two lines ("Canyon" / "Point"). A hub card with ✕ buttons and a "Not since connecting" row was wider than the screen, so the page scrolled sideways, and Last heard's four columns didn't fit, so its Length was cut off.

- **What changes:** 640 px and narrower, a hub row and Last heard's From cell stack: the tags and node number on the first line ("`HDC` 1990"), then the name with its frequency and tone, then the ISP, the **stats** and **map** links and a link note, beside the name when they fit and on the next line when they don't, and how the audio came in last, as on a wider screen ("Ridge Hill 147.300 `RF in`", "N0APP (CenturyLink) `app`"), even when that puts it on a line of its own. The node takes the row's full width, so a name breaks across lines only when it is longer than the screen is wide, and then between words; a long description wraps between words. An app user's callsign starts the second line, under their tag. A node's number or name in Last heard is no longer padded to a 44 px button, which opened gaps around it; its 44 px touch target stays, as an area round it that takes no room, under the **stats** and **map** links beside it.
- **Last heard:** each row puts the time, **Via** and **Length** on one line under their headings, then the From cell across the whole row, so all four fit a phone.
- **Hub cards:** the same way: **Connected**, **Last talked** and ✕ on one line under their headings, then the node across the whole row, so "Ridge Hill · 147.300 · PL 100.0" fits on its line. "Not since connecting" wraps if it must, so ✕ stays on the screen. The ✕ buttons and the Yes / Cancel questions stay 44 px.
- **The key:** the explainer's **Transmitting** sample stacks the same way on a phone.
- **Not changed:** wider than 640 px nothing changes ([names in columns](#names-in-columns-in-hub-rows-and-last-heard)). Everything shows in the same [order](#tags-first-in-hub-rows-and-last-heard) as before, with how the audio came in last.
- **Who sees it:** everyone who sees the hub cards and Last heard on a phone, including people who aren't logged in under `public = limited`.
- **Turn it on:** give nodes a `role` in `nodes.ini`. This reaches every site with node roles, with no setting (see [ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md), "Exceptions"). A site with no roles has no hub cards and keeps its Last heard columns, so it sees no change.

## Last heard's Length within reach (general fix)

Beside the hub cards, Last heard's four columns were wider than its column, and Fit the column cuts the column off, so Length and part of Via were clipped with no way to reach them. On a site without node roles, wider than 980 px, a Last heard row with an older date spilled past its panel and the whole page scrolled sideways.

- **What changes with node roles:** wider than 980 px, where Last heard sits beside the hub cards, an older row's When reads its date on a line above the time ("Dec 12" over "06:34:52 PM"); today's rows stay on one line and keep their seconds. A kerchunk tag sits on its own line above the length, Via wraps between words, and the table's outer cells drop the padding the panel already gives. With four-digit node numbers the columns fit in a window about 985 px wide or wider. Where they still don't (longer node numbers or labels), Last heard scrolls sideways inside its panel, and Fit the column still drops the rows that don't fit at the bottom.
- **What changes on every site:** wider than 980 px, a side panel whose table is wider than the panel (Last heard with an older row's date, an operator's Favorites) scrolls sideways inside the panel instead of spilling past it, so the page itself doesn't scroll sideways. At 980 px and narrower panels already worked this way. In an operator's Favorites in the side column, wider than 980 px, the cells get tighter padding and the outer cells none, so the table fits the panel in a 1,280 px window, Call and Where filled in, with names still breaking only between words; in a narrower one Favorites scrolls sideways. This part is a general fix (see [ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md), "Exceptions").
- **Not changed:** at 980 px and narrower, Last heard on a site with node roles looks as before, with stacked rows on a phone ([stacked rows](#stacked-rows-on-phones-in-hub-rows-and-last-heard)). A site with no roles reads When on one line, date and time together, as before. The time format and its seconds are unchanged.
- **Who sees it:** everyone who sees Last heard, including people who aren't logged in under `public = limited`.
- **Turn it on:** nothing to set. The side panels' sideways scroll reaches every site, and Favorites' tighter padding every site that shows Favorites in the side column (with node roles it is in the drawer instead); the date, kerchunk tag, Via and padding changes reach every site with node roles.

## Favorites on sites with roles

On a site with node roles, linking happens on the hub cards and repeater tiles, through Add and Move, where it's plain which of our nodes does it. The [Find & favorites](#find--favorites-drawer) drawer still had an older connect path: double-clicking a favorite or a Find a node result, or pressing Connect on a search result, sent a connect from the folded control bar's local node, which operators never chose and can't see. And a linked favorite was only coloured, without saying which of our nodes it was linked to.

- **The drawer is for watching:** for everyone, double-clicking a favorite or a Find a node result no longer connects, and Find a node results have no **Connect** or **Monitor** button; before, admins still had **Monitor** there. Find a node keeps **+ Favorite**. An admin monitors from [Advanced controls](#advanced-controls-announce-and-schedule-on-hub-menus).
- **A click:** an admin's click on a favorite or a search result still puts the node in [Advanced controls](#advanced-controls-announce-and-schedule-on-hub-menus)' Target. For operators, who have no Advanced controls, the node is plain text and a click does nothing, and Find a node doesn't tell them a click puts the node in the target box.
- **Where it's linked:** a favorite linked to one of our nodes names it by its label, under the number in the linked colour: "in Event 2" for a hub, "on Mesa Peak" for a repeater. A favorite linked to several names each one, in `nodes.ini` order ("in Hub, on Ridge Hill"). It follows the same live links as the colour, so it reads only our nodes the page shows.
- **Activity in the pickers:** the hub card's **Add** picker and the repeater tile's **Move** picker show each favorite's activity, as the Favorites table does: the transmitting dot, **Rx** and **Keyed** (with the exact age on hover), filling in as the stats arrive. So you can tell a quiet net hub from a busy one before linking. Favorites are [checked only while shown](#favorites-checked-only-while-shown-general-fix), and an open picker that lists favorites counts as showing them, through the same report the drawer sends: opening it starts the checks, beginning with the favorite checked longest ago, and closing it stops them unless the drawer is open too. A picker shows what the server already had the moment it opens, then catches up one favorite at a time. A Move picker that lists only hubs (a repeater whose links the hubs make) shows no favorites, so it starts no checks. Nothing else is fetched, and nothing runs in the background.
- **Favorites for one node:** a favorites file can hold a section for one of our nodes, `[<node>]` in the Supermon format, beside `[general]`, such as the outside nets only Event 2 joins. A hub card's **Add** picker and a repeater tile's **Move** picker offer the `[general]` entries plus the entries in that node's own section; an entry in another node's section isn't offered there, so a per-hub list doesn't clutter the other cards. The Favorites table still lists every entry, with "· 1995 only" after one node's entries.
- **Show on:** **Add** and **Add heading** (in [Edit list](#edit-list-in-favorites-general-change)) share a **Show on** choice in the Favorites header: **every node**, the default, writes to `[general]` as before, or one of our nodes writes to that node's section. It lists only the nodes your account may control, and goes back to every node once the entry is added. The choice is fixed once the entry exists: Edit list moves an entry only within its section, so to show it elsewhere, remove it and add it again. Find a node's **+ Favorite** always adds to `[general]`, for every node; to add a favorite for one node only, type it into the Favorites header and choose that node in **Show on** before **Add**. A node can be a favorite only once in a file, in whichever section.
- **Refused on the server:** `POST /api/favorites` takes an optional `section` (a node number; `general` or none for every node). The server refuses a section with HTTP 400 on a site without node roles, and with HTTP 403 for a node that isn't one of ours or that the account may not control (the same rule as the node's other controls). The same rule covers an entry already in one of our nodes' sections: renaming or moving it (`PATCH /api/favorites`) or removing it (`DELETE /api/favorites`, by its place or by its node) is refused with HTTP 403 unless the account may control that node, so an operator limited to one hub can't change another hub's list; in **Edit list** that list's **▲**, **▼**, **Rename** and **Remove** are greyed out for them, with the reason on hover. The server marks those entries (`locked` in `GET /api/favorites`, for operators only), so the page greys out a `menu = no` node's list too, a node the page's own node list leaves out. `[general]` entries, and those in a section for a node that isn't one of ours (left over from a Supermon file, say), stay open to every operator, so they can still be cleaned up; on a site without node roles no section is checked. Like every change, it needs the file's current [version](#favorites-version-check-general-change), and a refusal is in the action log.
- **Who sees it:** operators and admins, the only people who get the drawer and the pickers. The page receives nothing new.
- **Turn it on:** give nodes a `role` in `nodes.ini`; there is no setting. A site with no roles sees no change: a click puts the node in Target, a double-click, Connect and Monitor link from the control bar's local node, a linked favorite is coloured without a label, there are no pickers, and there is no **Show on**.
- **Hub demo:** log in as an operator, open **Find & favorites** and add node 1983 (Event 1's net): it reads "in Event 1". Double-clicking it, or any favorite, sends nothing. Then close the drawer and press **Add** on a hub card: node 27339 soon shows its dot, Rx 14% and Keyed. To make a per-hub list, choose **Show on** Event 2 and add node 28404: it shows in Event 2's **Add** picker, and in no other card's picker.

## Headings in place in Favorites (general fix)

A favorites file can hold Headings: entries with no node, either a group title or a command that isn't a link (Supermon-format files often have both). Favorites stacked every Heading at the top of the table, above all the nodes, so group titles like "Nets" and "Neighbours" named nothing.

- **What changes:** in file order, the order the table opens in, each Heading sits where the file puts it, across the row above the entries it names. A `[<node>]` section's Headings sit within that section, and sections come in the order the file first names them. Sorted by a column, the table leaves Headings out, since the groups they name no longer hold together. Clicking the sorted column a third time (ascending, descending, then file order) goes back to file order, with the Headings in place; before, the only way back was to reload the page.
- **Not changed:** a file with no Headings looks as before. Headings are still never linked to or run, and the file isn't changed.
- **Who sees it:** everyone who sees Favorites: operators and admins, in the side panel or, on a site with node roles, in the [Find & favorites](#find--favorites-drawer) drawer.
- **Turn it on:** nothing to set. This is a general fix (see [ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md), "Exceptions").

## Favorites version check (general change)

A favorites file is shared by the whole site, and Add and Remove rewrote it from whatever the server read at that moment. A page open since before someone else's change, or before an admin edited the file by hand, could act on a list it no longer showed. Now a change made from an old copy of the file is refused.

- **The version:** loading the favorites also loads the file's version, a hash of its text. Any change to the text counts, including an edit made in a shell and a settings backup restored on the Admin page, not only changes made through Favorites.
- **Changes:** **Add**, **Remove** and Find a node's **+ Favorite** send the version the page loaded. When the file has changed since, the server refuses the change with HTTP 409 and leaves the file as it is. The page reloads the list and says it changed, so you can try again on the list as it is now; **Add** keeps the node and name you typed. A site with no favorites file yet still starts one with the first **Add**.
- **The action log:** a refused change is logged as a refused **add favorite** or **remove favorite**, with the reason.
- **Who sees it:** operators and admins, the only people who may change favorites. Viewers, and people who aren't logged in, are refused as before.
- **Turn it on:** nothing to set. It reaches every site that keeps favorites, with or without node roles, and changes nothing until two changes to the same file cross.

## Keyed column in Favorites (general change)

Favorites showed how busy each favorite has been (Rx%) and how many links it has, but not when someone last keyed it, so a repeater busy this morning and one in use right now looked the same.

- **What changes:** the Favorites table gets a **Keyed** column after **Links**: how long ago the favorite's own receiver last keyed, from its AllStarLink stats. The receiver is the node's own channel: a radio, or software on that channel such as a parrot or a bridge, never audio arriving over links. It reads **now** while that receiver is keyed, otherwise a short age (45s, 12m, 3h, 2d) that counts on between checks, with the exact age and the time on hover ("Last keyed 12 min 7 s ago, at 10:31:05 AM").
- **"—":** a node whose receiver hasn't keyed since app_rpt started shows "—", with "No key-up on its own receiver since app_rpt started (a hub with no radio never has one)" on hover. That is every hub without a radio, and any repeater nobody has keyed since its last restart: app_rpt sets the last-keyed time when it starts, so the stats of a node with no radio would otherwise give an age that grows with its uptime. A favorite whose stats couldn't be read leaves the cell empty, as Rx% and Links do.
- **How it's worked out:** the server reads `keytime`, `apprptuptime` and the post's `time` from the node's stats. The last key was at `time − keytime`, counted from when the node posted, not from when the dashboard asked. app_rpt resets that time when its receiver keys and again when it unkeys, so the age runs from the end of the last over. It is unknown ("—") when `keytime` is within 60 seconds of `apprptuptime`, or any of the three is missing. **now** comes from the stats' own `keyed` flag alone (`1`, not a string `"0"`), never from the transmit percent, which audio arriving over links raises too; the transmitting dot still follows both, as before. Each favorite's activity on the live connection and in `GET /api/favorites` carries them as `last_keyed` (epoch seconds, or `null`) and `rx_keyed` (true or false).
- **Sorting:** click **Keyed** to sort with the most recent first (**now**, then the shortest ages); click again for the oldest first. "—" rows go last either way.
- **Not changed:** text only, with no row tint. No column is hidden on a phone; the table scrolls sideways inside its panel, as before. Favorites are still [checked only while shown](#favorites-checked-only-while-shown-general-fix), with no extra requests.
- **Who sees it:** operators and admins, who see Favorites. Someone who isn't logged in under `public = limited` still gets no favorites or their activity.
- **Turn it on:** nothing to set. This is a general change (see [ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md), "Exceptions"), so it reaches every site, with or without node roles.

## Edit list in Favorites (general change)

Operators could only add and remove favorites. Fixing a label meant removing the favorite and adding it again, which sent it to the bottom of the list, and nothing could reorder the list or add group titles. Only an admin could, by editing the raw file. Now operators and admins can arrange the list from Favorites.

- **Edit list:** a toggle in the Favorites header. While it's on, the table shows the list in file order, Headings included, with no activity columns, so clicking the list never connects or targets anything. Each entry, a favorite or a [Heading](#headings-in-place-in-favorites-general-fix), has **▲** / **▼**, **Rename** and **Remove**, and **Add heading** sits beside the toggle. Turn **Edit list** off to go back to the live table, which no longer has a **Remove** column: an entry is removed only here.
- **Every change saves straight away** and carries the file's [version](#favorites-version-check-general-change): if someone else changed the file after you loaded it, the change is refused, the list reloads and says so, and you can try again.
- **Rename** changes the label only. **▲** and **▼** move an entry one place within its section (`[general]`, or a `[<node>]` section for one local node) and never into another section, so a move never changes which nodes see an entry; at the section's top or bottom the button is greyed out. **Add heading** adds a group title (a label with an empty command) at the end of `[general]`, or, on a site with node roles, of the section chosen in [Show on](#favorites-on-sites-with-roles). **Remove** asks first, and works for Headings too.
- **Commands are never changed:** an entry's command comes back exactly as it was, after an edit and after **Add** or **Remove**. Before, any change rewrote a command's double quotes as single quotes; now a command holding a double quote is written in single quotes around it instead, so Supermon can still read it. A command that isn't a link (a "Say time" command, say) is treated as a Heading: it can be renamed, moved and removed, but it is never run. The file keeps the Supermon `label[]` / `cmd[]` format, and a `[<node>]` section with plain `label` / `cmd` keys keeps them. As with **Add** and **Remove**, a change rewrites the file without its comments.
- **By keyboard and touch:** every control is a button. After a move the keyboard stays on the same entry's button, so pressing **▼** again keeps moving it.
- **The action log:** each change is logged with the user and the file: **edit favorite**, **move favorite**, **add heading** and **remove favorite**, the entry named by its node, or a Heading by its label. A refused change is logged as refused, with the reason.
- **The API:** `PATCH /api/favorites` renames (`label`) or moves (`move`: `up` or `down`) the entry at place `at` (from 0) in `section`; `POST /api/favorites` with `heading` adds a Heading (with `section`, on a site with node roles, in that node's section); `DELETE /api/favorites` with `section` and `at` removes one entry, a Heading included (with `node`, as before, it removes that node). Each sends the file and its `version`.
- **Who sees it:** operators and admins, in the side panel or, on a site with node roles, in the [Find & favorites](#find--favorites-drawer) drawer. Viewers and people who aren't logged in get no **Edit list** button, and the server refuses their changes (HTTP 401).
- **Turn it on:** nothing to set. This reaches every site that shows Favorites, with or without node roles (see [ADR 0003](adr/0003-fork-features-are-opt-in-and-general.md), "Exceptions"). Without **Edit list** on, Favorites looks as before apart from the button and the **Remove** column it replaces.
