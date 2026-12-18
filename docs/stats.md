# Stats

The **Stats** button at the top of the page opens a day, week, month or year of the [daily totals](last-heard.md#daily-totals), for everyone who can see the dashboard. It is on for sites with [node roles](configuration.md#node-roles-labels-and-operators); a site without roles turns it on with `[history] stats_page = yes`. It needs Last heard on.

## What it shows

- **Day, Week, Month, Year** pick the period; the arrows step to the one before or after. Weeks run Monday to Sunday, and days midnight to midnight in `[history] timezone`.
- **The summary line** at the top is the whole system in one line: the QSOs on all the hubs and their talk time ("42 QSOs · 6h 10m talk time"). Both are the hubs' figures added up, so a QSO or a key-up heard on two hubs linked together counts on each. A site without hubs gets its nodes' key-ups and talk time (how long their own receivers were keyed) instead. With [connection history](connection-history.md) on, the line also says how many outside callers there were ("14 outside callers"; see [below](#sessions-and-talkers)).
- **Hubs**: a card for each hub that had something in the period, with three tiles: its [QSOs](last-heard.md#qsos), its talk time (how long the key-ups it heard directly lasted, outside talkers and kerchunks included) and its longest QSO (from the start of its first key-up to the end of its last; "—" with no QSOs). Then its activity timeline (see [below](#the-activity-timeline); QSOs by month for a year), and its outside talkers (see [below](#sessions-and-talkers)). Hover over a tile for what it counts.
- **Quiet**: the hubs, repeaters and bridges with no key-ups, no QSOs and no TX time in the period are named in one line ("Quiet this week: Event 2, DMR Bridge"; "Quiet all week" for a week that is over), and a hub there gets no card. Kerchunks alone leave a node quiet. An event hub that ran in the period gets its card.
- **Repeater health**, folded closed until you open it, holds the figures for looking after the system, in one table with a row per node:
  - each **hub**: the key-ups and kerchunks it heard directly (outside talkers included) and its **No reply** count;
  - each **repeater**: key-ups and kerchunks on its own receiver, **RX time** (how long its receiver was keyed) beside **TX time** (how long its transmitter was on, for any reason), its own No reply count, and a small chart of its key-ups by day (by month for a year; none for a day), on its own scale, with nothing drawn for days still to come;
  - each **bridge**: its TX time only, since its key-ups and RX time say nothing about a bridge.

  Every node is in the table, quiet ones too. On a site without roles each node gets a repeater's row, with **Talk time** and **Air time** for RX and TX time, and no No reply. **No reply** is an [unanswered key-up](last-heard.md#unanswered-key-ups): a key-up nobody answered within the quiet time. In a hub, the hub counts them; a repeater has its own only while it was in no hub. Below the table, **sessions by class** is one bar per hub that had sessions, split into Club, Partner, Linked, Member and Visitor, with each class's count under it. The page remembers which folds are open while it stays open.
- **Scheduled links**, for people who are logged in, on a site with node roles, also folded closed: what was heard during each run of a [scheduled link](scheduled-links.md#what-was-heard-during-each-run). See [below](#scheduled-links).
- **Compare with the previous period** puts an arrow and a percentage against the period before on the headline numbers, the summary line and the hub tiles ("14 QSOs ▼ 22%"), and on each figure in Repeater health. Where either period has none, it shows nothing, since "new" or "−100%" would say nothing; a drop to almost nothing reads ▼ 99%. While a period is still running, it is compared with the same stretch of the one before: this week to Thursday with last week to Thursday, 1-10 December with 1-10 November, this year to date with last year to the same date. A finished period is compared with the whole one before. The choice is remembered in the browser.

## The activity timeline

For a day, a week or a month, each hub card has a timeline: a row per day from midnight to midnight on the site's clock (`[history] timezone`), a day one row and a month about 30 thin ones, with the hours across the top. Each QSO is a block where it started, as long as it ran. A QSO that runs past midnight stays on the row of the day it started and runs on into a shaded strip past midnight, up to three hours; a longer one is cut there. A QSO across a change of the clocks ends where the clock then stood, so the night they go back one can end at an earlier time than it started. Days still to come are hatched.

Hover over a block, or tap it on a phone, for when it started and ended and how long it ran; the nearest block in the row answers, so a short QSO in a thin row is easy to hit. With the keyboard, Tab reaches the timeline, the arrow keys go from one QSO to the next (left and right in time, up and down a day), and Escape closes the details. Each block also has a label for screen readers. On a phone the whole 24 hours stay across the screen, with fewer hour labels. Blocks are drawn in the theme's accent color, so built-in, dark and custom themes all work.

Everything comes from the daily totals and the length kept for each QSO, so a year never scans Last heard. The API's typical length and the timeline's QSOs are worked out from the period's QSO lengths, each read in one pass. Each pass stops after the newest 50,000 lengths, where a QSO has one for its hub and one for each repeater in it, so a request does a fixed amount of work at most: on a very busy site the typical length and the timeline leave out the oldest QSOs of a long period. The timeline then says so, so those days don't read as quiet ones.

## How exact the counts are

- **Air time** on repeaters is app_rpt's own count of transmitter time (`TxTimeToday`), read every `nodestat_seconds`, so it matches app_rpt to within one read. On other nodes, and on a repeater whose AMI login refuses `NodeStat`, it is measured from polls, as before (see [daily totals](last-heard.md#daily-totals)). It is the same `tx_seconds` count as before: only where it comes from changed, so earlier days keep their polled figures.
- **Key-ups and kerchunks** on a repeater's receiver come from app_rpt's key events, so every one counts, however short, timed to when each event reached SM-Elite (see [exact key-ups](fork-features.md#exact-key-ups-from-key-events)). While a repeater's event session is down, turned off or not receiving, they are counted from polls instead, and one shorter than the time between two polls (0.4 s on repeaters) can fall between them and be missed. A key-up is never a kerchunk, so the two are always separate counts. app_rpt's own "key-ups" and "kerchunks" count other things (transmitter key-ups, and local transmissions that reach a courtesy tone), so they aren't shown here; see the [glossary](../GLOSSARY.md).
- **QSOs** are worked out from the transmissions each hub heard directly, so they are as exact as Last heard. A QSO counts on the day it started. Its length is from the start of its first key-up to the end of its last, and kerchunks count for nothing. The API's typical QSO is the middle one of the whole period (the median), so one very long QSO hardly moves it.
- **QSO lengths** have been kept since 0.2.24+fork12. Days counted before that have QSOs and a longest, but no typical length and nothing on the timeline, until [`import-archive --recount`](import-archive.md#recounting-past-days-qsos) counts them again. Days counted while kerchunks still kept a QSO going keep those figures until then too.
- **No reply** (unanswered key-ups) is worked out along with the QSOs. Where every day of the period is from before they were counted, Repeater health shows a dash, until [`import-archive --recount`](import-archive.md#recounting-past-days-qsos) counts them. A period with some such days adds up the others, and hovering the figure says how many days it leaves out.

## Sessions and talkers

Sessions by class, the busiest outside talkers and the summary line's outside callers come from [connection history](connection-history.md), so they need `[sessions] enabled = yes`. With it off, each hub card and Repeater health say so, and the summary line leaves the outside callers out.

- **Sessions by class** are counted on the day each session connected, on each hub.
- **Outside callers** in the summary line are the different visitors, members and Linked nodes that connected to any hub in the period (to any node, on a site without hubs), whether they talked or not. Each node number or callsign counts once, however many hubs or sessions it had. Club and partner nodes aren't counted. Where connection history starts after the period does, the line says from when ("9 outside callers since Sep 19"), and it shows no arrow unless connection history holds both the period and the one it is compared with. A period that ended before connection history starts leaves the figure out.
- **Outside talkers** are the visitors, members and Linked nodes (outside nodes a hub or repeater dialed) on each hub that talked, ranked by talk time, from the sessions that connected in the period (a link that came up before the period started isn't in it). Club and partner sessions are the site's own nodes and its partners' hubs and repeaters, so they aren't listed. Up to 10 per hub, each with its node number or callsign, its latest description (where it is from), and a bar of its talk time. Someone on a phone app is a callsign with an **app** tag. Without roles, each node gets its own list. The API also gives each one's sessions, key-ups and class.
- Connection history keeps sessions for `[sessions] keep_days` (90 by default), so the list for an older period, or a whole year, covers only what is still kept. The page says so. It keeps a link that is still up however long ago it connected, so the outside callers count from `keep_days` ago, or from the oldest session kept where that is later.
- **No addresses:** the list shows the node number or callsign and its description, never an IP address or ISP, to anyone, operators and admins included. Use the Connections page for those.

## Scheduled links

Each [scheduled link](scheduled-links.md) that ran in the period or the one before it has a table of its runs, newest first: the runs in the period, and earlier ones to make up at least 10. At most the newest 60 are listed. A run shows when the link was up, its first and last key-up, the key-ups, kerchunks and RX time on each repeater, how many different outside nodes talked, and the key-ups nobody answered (**No reply**).

The key-ups are how often each repeater's receiver was keyed, not how many people took part, which a receiver can't tell. Outside talkers are the different outside nodes heard: everyone who talks through the same node counts as one. Hover over a column's heading for how it is counted. [Scheduled links](scheduled-links.md#what-was-heard-during-each-run) says what counts and from when until when. Runs that share a name but not a node or target have a table each. Someone who isn't logged in sees no such section, under any `public` value.

## Settings

| `[history]` key | Default | Meaning |
| --- | --- | --- |
| `stats_page` | `auto` | `auto`: the Stats button shows on sites with node roles. `yes`: show it on any site. `no`: never. |
| `nodestat_seconds` | `5` | How often each repeater's air time is read from app_rpt |
| `qso_quiet_seconds` | `300` | How long a hub has no key-up before the next one begins a new QSO, and how long a key-up waits for an answer |

## API

`GET /api/stats?period=week&day=2026-12-09` returns the period (`day`, `week`, `month` or `year`; default `week`) holding `day` (default today; a later day is refused):

- `enabled`, `timezone`, `today`, `period`, `start` and `end` (the whole calendar period), and `by` (`day`, or `month` for a year). With hubs, `qso_quiet_seconds` too, and for a day, a week or a month `qso_list`: `{hub: [{"started", "seconds"}]}`, every QSO that started in the period on each hub (an empty list for a hub with none), by when it started, with `started` on the site's clock, such as `2026-12-07T19:45:00-07:00`, and `seconds` its whole length, past midnight included. Beside it, `qso_list_cut` is `true` when the cap on lengths read per request (above) left the oldest out, else `false`. A year has neither. It replaced `longest_qsos`, the 10 longest.
- `current` and `previous`: the same shape as [`/api/totals`](last-heard.md#api) (`from`, `to`, `by`, `periods`, `total`). `current.to` is today while the period is running.
- `talkers`: `{"enabled": false}` with connection history off, else `{"enabled": true, "keep_days", "nodes": {node: [{"remote", "desc", "class", "sessions", "keyups", "talk_seconds"}]}}`.
- `summary`: the summary line's figures that the totals don't hold. With connection history on, `callers`: `{"count", "previous", "since"}`, the different outside callers in the period (`count`) and in the period it is compared with (`previous`, `null` unless connection history holds all of that one), and the day connection history starts (`since`, such as `2026-09-19`, or `null` when it holds the whole period). With connection history off, `callers` is absent.

- `runs`, for a logged-in user on a site with node roles: `[{"name", "node", "target", "planned_start", "planned_end", "linked", "dropped", "first_keyup", "last_keyup", "repeaters", "outside_talkers", "unanswered", "settled"}]`, the runs of each scheduled link together, newest first. Times are on the site's clock, and the key-up times are `null` for a run with none. `repeaters` is `[{"node", "keyups", "kerchunks", "talk_seconds"}]`, and `settled` is false while the figures may still change. For anyone else the key is absent.

With the page off (or Last heard off), the reply is `{"enabled": false}`. It is open to someone who isn't logged in unless `public = none` (`limited` keeps it open).
