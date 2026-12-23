# Last heard

Last heard lists who keyed up, where, and for how long. It needs `[history] enabled = yes` (the default); entries are kept for `keep_days` (default 90). Each browser picks how many rows it shows under **Settings**, then **Display**: 5, 10, 25 or 50, or, on a site with [node roles](configuration.md#node-roles-labels-and-operators), **Scrolling list**, the default there. Other sites default to 5.

With node roles, the **Scrolling list** fills the right column and scrolls inside it, the panel no taller than the window. It starts with the latest 50 rows and loads older ones as you near the bottom, until there are no more (500 at most, fewer on a site with many nodes). If older rows don't load, the rows shown stay, with a note and **Try again**. Someone talking now stays at the top under the column headings while you scroll, and new rows don't move the rows you are reading. Where Last heard is below the hub cards or maps (980 px and narrower, 1248 px where the maps show [full repeater cards](features.md#network-map-full-repeater-cards), and on a phone), it doesn't scroll inside itself: it shows 10 rows, and **Show more** adds 25. Rows from an earlier day sit under a heading with the date ("Sunday, December 13"), so each row's **When** is the time alone. A fixed 5, 10, 25 or 50 shows that many, with the same headings. Beside the hub cards or maps, **Hide** in its heading folds Last heard to a tab on the right edge, which brings it back; the browser remembers it, and the tab carries a dot while someone is talking ([Hide Last heard](features.md#hide-last-heard)).

With node roles, Last heard's heading can narrow the list to one of your hubs or to some repeaters ([Last heard filter](features.md#last-heard-filter)). Its dropdown starts at **All** and offers each hub on the page, a partner's included: a hub lists every transmission heard on it, RF from the repeaters linked to it at the time included. **Choose repeaters…** beside it opens a checklist of the repeaters and bridges on the page, and the list then shows what started on the ones checked: their own RF, and talkers on their own links from outside, not the hub's traffic they passed on. Outside nodes aren't offered. The heading says what it is set to ("Last heard · Hub"), and a choice that matches nothing says so ("Nothing heard on Hub since the log started.", "Nothing from Ridge Hill since the log started."). Someone talking now, new rows and older rows all follow it. Only Last heard narrows: the maps, the stats and **Settings → Nodes** stay as they are, and the choices are only nodes the page shows. The browser remembers the choice; one whose nodes aren't on the page (a node removed, or left out in **Settings → Nodes**) shows **All** until they are back.

## One row per transmission

Every node ASL Repeater Manager watches records its own key-ups: its local receiver keying, and each link whose audio comes in. On a linked network the same audio is heard on several of them. One RF key-up on a repeater is recorded on the repeater (its receiver), on the hub (the link from that repeater), and on every other repeater in the hub (the link from the hub).

Last heard groups those records into one row per **transmission**, shown at its **origin**:

- A key-up whose audio came over a link from another node ASL Repeater Manager watches is an **echo**. It is stored, but not shown as a row of its own.
- An echo with no record on the node it came from around that time is shown as its own row after all, as it was before this grouping. That happens when ASL Repeater Manager can't read that node (it is down, or its AMI login fails), so a site with an unreadable node loses no rows, and when that node sent audio it didn't hear itself, such as an ID or announcement played on a hub (without node roles, one row on each node that heard it). A live echo waits a second for its origin to show before it is listed.
- With [node roles](configuration.md#node-roles-labels-and-operators), echoes from one of your hubs that has no record of them are placed two more ways. A hub only polls, so its poll can miss a short relay that its repeaters record exactly. When such echoes start up to a second after an RF key-up on another repeater begins and last no more than a second longer than it, they are that key-up passed on: its row gets the hub under **Via**, as if the hub had recorded it, and is counted for the hub. Any other repeater's key-up qualifies, since the rows don't record which hub a repeater was in at the time; of two that fit, the later one to start gets it. Otherwise, echoes from the hub that overlap each other are the hub's own audio (an ID, telemetry, an announcement): one row, from the hub, with every node that carried it under **Via**, counted as before (for no hub, or for a linked hub that recorded it). Older days read the same way, since the grouping happens when Last heard is read. A site without roles is unchanged.
- Everything else is an origin: a node's own receiver, or a link from a node ASL Repeater Manager does not watch (an outside node, an app user, a reflector).
- A page that shows only some nodes lists every transmission heard on any of them, so a page showing just the hub still lists a repeater's RF key-ups.

The grouping happens when Last heard is read; the stored records stay one per node and source ([ADR 0001](adr/0001-last-heard-merges-on-display-only.md)). With nodes that aren't linked to each other, every record is its own origin, so Last heard looks as it always has.

With [node roles](configuration.md#node-roles-labels-and-operators) set, the rows read by origin (**From**) and the way in (**Via**): "`HDC` 1990 · **Ridge Hill** `RF in`" via "Hub" (a repeater with a [`frequency`](configuration.md#node-roles-labels-and-operators) shows it after its name, "`HDC` 1990 · **Ridge Hill** 147.300 `RF in`"; its tone stays on the tile), or an outside talker with the hub they talked on ("`Member` 1981 · N0OUT Home station" via "Hub"). Every From cell reads in one order, the same as the hub rows: who it is first (the site or partner tag, or the link class: a site or partner tag leaves out the Club or Partner it stands for), then the node number, then the name (a repeater's label, or a node's callsign and description), then the rest (the frequency, the description, an app user's ISP in parentheses, the **stats** and **map** links), then how the audio came in (`RF in`, `app`). An app user has no number, so its row reads "`Member` N0APP `app`", or "`Member` N0APP (CenturyLink) `app`" for someone who sees ISPs. Wider than 640 px, the tags, numbers and names sit in columns, so every name starts at one place; where Last heard is too narrow for that, each name starts a line of its own under its tags and number ([names in columns](features.md#names-in-columns-in-hub-rows-and-last-heard)). **Via** is left out while every row shown says the same (only one hub chosen, say), and comes back once one doesn't. A kerchunk tag sits beside its length, shortened to `k` where the column is narrow. Beside the hub cards (wider than 980 px), Via wraps, and the table's outer cells drop the padding the panel already gives, so the four columns fit; where they still don't (long node numbers or labels), Last heard scrolls sideways inside its panel ([Length within reach](features.md#last-heards-length-within-reach-general-fix)). On a phone each row stacks: the time, Via and Length on one line, then the tags and number, then the name, then the ISP and links (on a line of their own when they don't fit beside it), with `RF in` or `app` last ([stacked rows](features.md#stacked-rows-on-phones-in-hub-rows-and-last-heard)). A talker that came in on a repeater's own link names the repeater, then its hub when it is in one ("Valley · Valley Hub"). The hubs are read from which hubs heard the origin directly, so older rows keep the hub they were in at the time. The **Via** column was called **Hub** until it also named a repeater's direct link. An outside talker's row carries the class its link had when it keyed up (Club, Partner, Linked, Member or Visitor; see [Connection history](connection-history.md#class)), which the row keeps after the link drops; the API sends it as `class` on link rows. Rows stored before the dashboard had classes carry none. A Linked node (an outside node a hub or repeater dialed) can be many stations, so its row reads "1983 (+12 linked)": the node and the nodes behind it when the key-up started. The API sends that count as `linked` on Linked rows. app_rpt reports only the whole tree a node reaches, never which link each node sits behind, so the count is the dialer's linked nodes less every node it reaches another way (its other links, and the links of our own nodes beyond them). When a hub or repeater has two outside links that each have nodes behind them, each row counts both trees.

A [bridge](features.md#bridges-in-their-hub) has no `RF in`: what it hears comes from its talkgroup. With [`talkers`](features.md#digital-talkers-on-a-bridge) set, its row says who that was instead: "`HDC` 1988 · **DMR Bridge** · **N0CALL via DMR**".

Someone talking now is at the top, with **Now** for the time and a running **Length**. With node roles, or with the [network map](features.md#network-map) on, that is a timer, "0:08", and the map shows [the same one](features.md#network-map-the-talkers-timer). A finished row reads "8s".

Talkers behind a node ASL Repeater Manager doesn't watch still show as that node: AllStar reports only the direct link audio came in on.

## Kerchunks

Every key-up is kept, however short. A key-up on a node's own receiver shorter than `kerchunk_seconds` (default 1.5 s) is a **kerchunk**: it is tagged "kerchunk" in the list. With [node roles](configuration.md#node-roles-labels-and-operators) set, only nodes with `role = repeater` have kerchunks; without roles, any node's receiver does. Short link key-ups are not tagged. To hide kerchunks in one browser, tick **Hide kerchunks** under **Settings**, then **Display**.

| `[history]` key | Default | Meaning |
| --- | --- | --- |
| `kerchunk_seconds` | `1.5` | Local-receiver key-ups shorter than this are tagged as kerchunks |

## Polling

The local receiver has no timer in AllStar, so a poll only sees it keyed while the poll lands. On nodes with `role = repeater`, ASL Repeater Manager instead takes the local receiver's key-ups from app_rpt's key events, which come on every change however short the key-up, kerchunks included ([exact key-ups](features.md#exact-key-ups-from-key-events)). Polls count them on other nodes, and on a repeater while its event session is down, turned off (`key_events = no`) or not receiving; there a key-up shorter than the time between two polls can fall between them and be missed. Link key-ups are exact either way, since app_rpt keeps a timer for each link. Nodes with `role = repeater` are polled every 0.4 s, the fastest ASL Repeater Manager polls, whatever their `pollinterval`. ASL Repeater Manager polls all its nodes in one cycle that runs as often as its fastest node needs, so while a repeater is polled, every node is polled every 0.4 s. Sites without repeaters keep their `pollinterval` (0.4 s at the fastest, 1 s by default).

## Daily totals

ASL Repeater Manager also counts what Last heard records, per day, in `totals.db` in the data folder. The counts are never pruned, so they outlive the entries in Last heard.

| Count | For | Where it comes from |
| --- | --- | --- |
| `keyups` | every node but hubs | Key-ups on the node's own receiver, kerchunks not among them |
| `kerchunks` | every node but hubs (with roles, repeaters) | The ones shorter than `kerchunk_seconds`, by the same rule as [Last heard](#kerchunks), counted apart: 37 key-ups and 10 kerchunks are 47 keyings |
| `talk_seconds` | every node | How long the node's own receiver was keyed, kerchunks included: talk time |
| `tx_seconds` | every node | How long the node's transmitter was keyed for any reason (repeating, network audio, IDs, telemetry): air time, also called TX time |
| `keyups` | hubs | Key-ups the hub heard directly (see [one row per transmission](#one-row-per-transmission)), outside talkers' included, kerchunks not among them |
| `kerchunks` | hubs | The repeaters' kerchunks the hub heard directly |
| `transmission_seconds` | hubs | The total length of those key-ups and kerchunks |
| `outside_talkers` | hubs | How many different outside nodes started a transmission the hub heard that day (only the count is kept) |
| `qsos` | hubs | [QSOs](#qsos) on the hub |
| `qso_seconds` | hubs | Their total length |
| `qso_longest_seconds` | hubs | The longest QSO that day |
| `qso_typical_seconds` | hubs | A typical QSO that day: the middle one by length (the median) |
| `qsos` | repeaters | The QSOs the repeater took part in: those holding one of its key-ups |
| `unanswered` | hubs | [Key-ups nobody answered](#unanswered-key-ups) on the hub |
| `unanswered` | repeaters | Key-ups on the repeater's own receiver nobody answered while it was in no hub |

A key-up is never a kerchunk, so no count holds both. Hub counts need [node roles](configuration.md#node-roles-labels-and-operators); without them, each node gets its own counts and there are no hub counts.

- **Days** run from midnight to midnight in `[history] timezone` (blank: the system's zone), and are 23 or 25 hours on daylight saving days. A key-up belongs wholly to the day it started, even if it ran past midnight. TX time is counted as it happens.
- **Air time** on nodes with `role = repeater` is app_rpt's own count, `TxTimeToday`, read with `RptStatus` / `NodeStat` every `nodestat_seconds` (5 s by default). The change between two reads is added, so it is exact however short the transmissions were; a read-only AMI login can read it. When the count goes down (Asterisk restarted, or the node passed midnight), the new count is added from 0. The last reading is saved with the totals, so a restart of ASL Repeater Manager neither loses nor repeats any. If ASL Repeater Manager was stopped across a reset (a reading from an earlier day, or app_rpt's count since it started has gone down), the new count is added from 0 as well.
- **Other nodes**, and a repeater whose login refuses `NodeStat` or doesn't answer it, get air time from each poll, which says only whether the transmitter is keyed at that moment: time between two polls counts in full when both saw it keyed, and half when one did. Polls more than 5 s apart (an unreadable node, a stalled poll) add nothing. A repeater goes back to this when `NodeStat` fails, and is asked again a minute later. Air time is saved once a minute either way.
- **Restarts:** at startup, today's counts are recounted from Last heard, so they are right after a restart or a crash; air time is not in Last heard and keeps its saved value. Earlier days are recounted only when you run [`import-archive --recount`](import-archive.md#recounting-past-days-qsos).
- With node roles, each repeater tile shows today's key-ups, kerchunks, talk time (**RX time**) and air time (**TX time**), one per line (and **Unanswered** for a repeater in no hub), and each hub card today's QSOs, unanswered key-ups, key-ups, kerchunks and talk time ("Today 4 QSOs (longest 42:10, typical 3:20) · 3 unanswered · 52 key-ups · 6 kerchunks · 18:40 talk"). With one QSO it gives just that one's length. With the network map on, the [hub box](features.md#network-map-the-hub-box) lists them one per row instead.
- The [Stats](stats.md) page shows them by day, week, month or year.
- **Days before the dashboard:** if your nodes kept app_rpt's activity log (`archivedir`), [import-archive](import-archive.md) fills in each node's key-ups, kerchunks and talk time for the days before its first count here, and Last heard for the days before its first entry.
- **Upgrading:** in older versions `keyups` counted kerchunks too, and a hub's counts were `transmissions` and `transmission_kerchunks`. The service converts the stored days once, when it first starts (see [Key-ups and kerchunks counted apart](features.md#key-ups-and-kerchunks-counted-apart)).

### QSOs

A QSO is a stretch of at least two key-ups on a hub with at least `qso_quiet_seconds` of quiet (5 minutes by default) on either side. It is worked out from the transmissions each hub heard directly, the same ones Last heard shows:

- A key-up that starts `qso_quiet_seconds` or more after the hub's previous one ended begins a new stretch. Outside talkers on the hub count as key-ups. Kerchunks count for nothing here: they neither keep a stretch going nor break the quiet, so two calls eight minutes apart stay two calls when someone kerchunks in between.
- One key-up and then quiet is a call nobody answered ([unanswered](#unanswered-key-ups)), not a QSO. A stretch becomes a QSO when its second key-up ends, and counts on the day the stretch started, even when it runs past midnight.
- Each hub counts its own QSOs. A repeater took part in a QSO when one of its key-ups is in it; that is counted on the repeater.
- A QSO's length runs from the start of its first key-up to the end of its last. Each hub keeps the total and the longest, and each QSO's own length. A **typical** QSO is the middle one by length: half ran longer, half shorter. One very long QSO hardly moves it.
- However long it runs, a QSO is a QSO. The dashboard doesn't guess which ones were nets ([ADR 0005](adr/0005-nets-are-scheduled-links-never-detected.md)); the [Stats](stats.md) page lists the longest, with when they started.
- On RF nobody can tell who is talking, so a QSO says that a conversation happened, not who was in it.
- At startup, today's QSOs are recounted from Last heard with the rest; a stretch begun before midnight stays that day's.
- Earlier versions let a kerchunk keep a stretch going. Past days keep the figures counted that way until [`import-archive --recount`](import-archive.md#recounting-past-days-qsos) counts them again, which it can for days Last heard still holds.

### Unanswered key-ups

A key-up is unanswered when the hub heard no other key-up within `qso_quiet_seconds` before or after it, whatever its length. It is the stretch above that never got its second key-up, so a call is either part of a QSO or unanswered, never both.

- A reply on another repeater in the same hub, or from an outside talker the hub heard, answers it. A reply on another hub doesn't, even when the two hubs are linked. Kerchunks answer nothing and are never unanswered themselves.
- It is counted once the quiet has passed, with no later key-up needed. Until then, and while someone is still talking who started in time, it could still be answered and isn't shown.
- It counts on the day the key-up started, like a QSO. A call just before midnight that is answered just after it is a QSO on the first day and unanswered on neither.
- A key-up counts where it was heard. One that a hub heard counts on the hub. One made on a repeater in no hub counts on the repeater, where anything it hears answers it: its own receiver, or a link. Audio that only came in over a link is not the repeater's key-up, so it is never unanswered there.
- When a repeater joins a hub, what it hears there can still answer the call it made before. When it leaves one, its next key-up goes on from what it heard in the hub.
- If the service is stopped while a key-up could still be answered, the key-up counts as unanswered, since no answer was recorded.
- Days from before these were counted have no figure: the Stats page shows a dash for **No reply**, and the API gives `null`. [`import-archive --recount`](import-archive.md#recounting-past-days-qsos) counts them for days Last heard still holds.

### The quiet setting

`qso_quiet_seconds` is only about when a conversation is over. It has nothing to do with the quiet window of app_rpt's kerchunk filter (`first_keyup_inactivity_time`), which is about how long a repeater has been asleep, so the two can differ. QSOs need hubs, so a site without node roles has none, and no unanswered key-ups either.

The `net_minutes` setting was removed along with the count of "nets" it made from long QSOs. An old `net_minutes` still loads and is ignored, with a warning in the log.

To check the counts against app_rpt over a day, run `asterisk -rx "rpt stats 1990"` (with your node number) on the node shortly before midnight and compare it with the day's totals (`/api/totals?nodes=1990`). On a repeater, "TX time today" should match `tx_seconds` to within one read, since that is where it comes from; on other nodes it should be close. "Keyups today" counts the transmitter keying for any reason (network audio and IDs too), so it is higher than `keyups`, which counts only the node's own receiver and leaves kerchunks out. "Kerchunks today" uses app_rpt's own rule, not `kerchunk_seconds`. app_rpt resets its counts at midnight on the Asterisk host's clock, so set `timezone` to the same zone, or leave it blank on the same machine.

| `[history]` key | Default | Meaning |
| --- | --- | --- |
| `timezone` | blank (the system's) | The time zone days run in, such as `America/Denver` |
| `nodestat_seconds` | `5` | How often each repeater's air time is read from app_rpt (`NodeStat`) |
| `qso_quiet_seconds` | `300` | How long a hub has no key-up before the next one begins a new [QSO](#qsos), and how long a key-up waits for an answer before it is [unanswered](#unanswered-key-ups) |
| `keep_days` | `90` | How long Last heard entries are kept; the totals are kept forever |

## API

`GET /api/heard?nodes=1990,1993&limit=50` returns `{"enabled", "items", "live"}`. Each item is one transmission: the origin record's `id`, `node`, `source`, `desc`, `kind` (`local` or `link`), `started`, `ended`, `seconds` and `live` (and `talker` and `talker_mode` where a bridge's [digital talker](features.md#digital-talkers-on-a-bridge) is known), plus `kerchunk`, `heard_on` (every watched node that heard it, origin first) and `hubs` (the hubs that heard it directly). `limit` counts transmissions. Add `kerchunks=no` to leave kerchunks out. One request reads a bounded number of stored records, so on a log that is nearly all kerchunks, `kerchunks=no` can return fewer than `limit`. Add `origin=yes` to keep only the transmissions that started on one of `nodes` (its own receiver, or a talker on its own link: an outside node, an app user, a reflector), not those it heard from another watched node; [Last heard's filter](features.md#last-heard-filter) asks this way for repeaters. It applies to `live` too.

`GET /api/totals?from=2026-11-01&to=2026-12-31&by=month&nodes=1990,1993` returns the daily totals summed over periods: `by` is `day` (the default), `week` (Monday to Sunday), `month` or `year`, and the first and last periods are cut to the range. `from` and `to` are days like `2026-12-09`, inclusive, at most 3660 days apart, and default to today; `nodes` defaults to every node. The reply is `{"enabled", "timezone", "today", "from", "to", "by", "periods": [{"start", "end", "nodes": {node: counts}}], "total": {node: counts}}`. Every node has the four node counts, hubs the hub counts too, and on a site with hubs repeaters their `qsos`, zero when nothing happened. `outside_talkers` is a count per day, so it can't be added up: a period gives its busiest day's count as `outside_talkers_peak`. `qso_longest_seconds` is the longest of any day in the period. `qso_typical_seconds` is the middle one of all the period's QSOs; it is 0 with no QSOs, or when their lengths weren't kept yet (before 0.2.24+fork12), and it goes by the newest 50,000 lengths in the range. With node roles, hubs and repeaters also have `unanswered`, and the reply and each period have `unanswered_uncounted_days`: how many days with key-ups are from before unanswered ones were counted. Those days add nothing to `unanswered`, which is `null` when the period has no others. With [connection history](connection-history.md#daily-totals) on, nodes that had sessions also have `sessions_club`, `sessions_partner`, `sessions_linked`, `sessions_member` and `sessions_visitor` (absent means zero). With Last heard off, the reply is `{"enabled": false}`.

With node roles, the websocket also sends `{"type": "today", "data": {"day", "qso_quiet_seconds", "nodes": {node: counts}}}` to every page when today's counts change (TX time at most once a minute) and at midnight, and on connecting.

Each AllStar node number in the From (or Node) column has small **stats** and **map** links to AllStarLink's page for the node and its bubble chart of the linked tree. They open in a new tab; see [Features](features.md#links-to-allstarlink-stats-and-the-bubble-chart-general-change).
