# Stats

The **Stats** button at the top of the page opens a day, week, month or year of the [daily totals](last-heard.md#daily-totals), for everyone who can see the dashboard. It is on for sites with [node roles](configuration.md#node-roles-labels-and-operators); a site without roles turns it on with `[history] stats_page = yes`. It needs Last heard on.

## What it shows

- **Day, Week, Month, Year** pick the period; the arrows step to the one before or after. Weeks run Monday to Sunday, and days midnight to midnight in `[history] timezone`.
- **Repeaters** (every node, on a site without roles): key-ups and kerchunks on the node's own receiver, the kerchunks stacked at the start of the bar ("37 key-ups · 10 kerchunks"), talk time, air time (how long the transmitter was on, for any reason; **RX time** and **TX time** on a site with node roles), and, on a site with hubs, the QSOs each repeater took part in, one bar per repeater on one scale. Repeaters that had [unanswered key-ups](last-heard.md#unanswered-key-ups) while in no hub get a bar for those too. For a week or a month, each repeater also gets its key-ups and kerchunks by day (by month for a year), on a scale shared by all of them. Days still to come are hatched.
- **Hubs**: the [QSOs](last-heard.md#qsos) on each hub, the longest, a typical one (the middle one by length: half ran longer, half shorter) and the average, the [unanswered](last-heard.md#unanswered-key-ups) key-ups, the key-ups and kerchunks the hub heard directly, their talk time, the number of different outside nodes heard on the busiest day, QSOs by day, its 10 longest QSOs with when each started, sessions by class, and the busiest outside talkers. Hover over QSOs or Unanswered for what counts as one.
- **Scheduled links**, for people who are logged in, on a site with node roles: what was heard during each run of a [scheduled link](scheduled-links.md#what-was-heard-during-each-run). See [below](#scheduled-links).
- **Compare with the previous period** puts the period before beside each figure ("was 64 · −17%") and as a tick on each bar. While a period is still running, it is compared with the same stretch of the one before: this week to Thursday with last week to Thursday, 1-10 December with 1-10 November, this year to date with last year to the same date. A finished period is compared with the whole one before. The choice is remembered in the browser.

Everything comes from the daily totals and the length kept for each QSO, so a year never scans Last heard. The typical length is worked out from the period's QSO lengths, read in one pass over an index that covers it, and so is the list of the longest. Each pass stops after the newest 50,000 lengths, where a QSO has one for its hub and one for each repeater in it, so a request does a fixed amount of work at most: on a very busy site the typical length and the list leave out the oldest QSOs of a long period.

## How exact the counts are

- **Air time** on repeaters is app_rpt's own count of transmitter time (`TxTimeToday`), read every `nodestat_seconds`, so it matches app_rpt to within one read. On other nodes, and on a repeater whose AMI login refuses `NodeStat`, it is measured from polls, as before (see [daily totals](last-heard.md#daily-totals)). It is the same `tx_seconds` count as before: only where it comes from changed, so earlier days keep their polled figures.
- **Key-ups and kerchunks** on a repeater's receiver come from app_rpt's key events, so every one counts, however short, timed to when each event reached SM-Elite (see [exact key-ups](fork-features.md#exact-key-ups-from-key-events)). While a repeater's event session is down, turned off or not receiving, they are counted from polls instead, and one shorter than the time between two polls (0.4 s on repeaters) can fall between them and be missed. A key-up is never a kerchunk, so the two are always separate counts. app_rpt's own "key-ups" and "kerchunks" count other things (transmitter key-ups, and local transmissions that reach a courtesy tone), so they aren't shown here; see the [glossary](../GLOSSARY.md).
- **QSOs** are worked out from the transmissions each hub heard directly, so they are as exact as Last heard. A QSO counts on the day it started. Its length is from the start of its first key-up to the end of its last, and kerchunks count for nothing. The typical QSO is the middle one of the whole period (the median), so one very long QSO hardly moves it; the average is the QSOs' total length over their number, so it does.
- **QSO lengths** have been kept since 0.2.24+fork12. Days counted before that have QSOs, a longest and an average, but no typical length and no list (the page shows "—"), until [`import-archive --recount`](import-archive.md#recounting-past-days-qsos) counts them again. Days counted while kerchunks still kept a QSO going keep those figures until then too.
- **Unanswered key-ups** are worked out along with the QSOs. Days from before they were counted show "not counted" until [`import-archive --recount`](import-archive.md#recounting-past-days-qsos) counts them. A period with some such days adds up the others and says how many it leaves out ("2 days not counted"); the comparison then shows no percentage.

## Sessions and talkers

Sessions by class and the busiest outside talkers come from [connection history](connection-history.md), so they need `[sessions] enabled = yes`. With it off, each hub says so.

- **Sessions by class** are counted on the day each session connected.
- **Busiest outside talkers** are the visitors, members and Linked nodes (outside nodes a hub or repeater dialed) on each hub, ranked by talk time, from the sessions that connected in the period (a link that came up before the period started isn't in it). Club and partner sessions are the site's own nodes and its partners' hubs and repeaters, so they aren't listed. Up to 10 per hub, each with its sessions in the period (talking or not), key-ups on the link and talk time, under its latest description and class. Without roles, each node gets its own list.
- Connection history keeps sessions for `[sessions] keep_days` (90 by default), so the list for an older period, or a whole year, covers only what is still kept. The page says so.
- **No addresses:** the list shows the node number or callsign and its description, never an IP address or ISP, to anyone, operators and admins included. Use the Connections page for those.

## Scheduled links

Each [scheduled link](scheduled-links.md) that ran in the period or the one before it has a table of its runs, newest first: the runs in the period, and earlier ones to make up at least 10. At most the newest 60 are listed. A run shows when the link was up, its first and last key-up, the key-ups, kerchunks and RX time on each repeater, how many different outside nodes talked, and the unanswered key-ups.

The key-ups are how often each repeater's receiver was keyed, not how many people took part, which a receiver can't tell. [Scheduled links](scheduled-links.md#what-was-heard-during-each-run) says what counts and from when until when. Runs that share a name but not a node or target have a table each. Someone who isn't logged in sees no such section, under any `public` value.

## Settings

| `[history]` key | Default | Meaning |
| --- | --- | --- |
| `stats_page` | `auto` | `auto`: the Stats button shows on sites with node roles. `yes`: show it on any site. `no`: never. |
| `nodestat_seconds` | `5` | How often each repeater's air time is read from app_rpt |
| `qso_quiet_seconds` | `300` | How long a hub has no key-up before the next one begins a new QSO, and how long a key-up waits for an answer |

## API

`GET /api/stats?period=week&day=2026-12-09` returns the period (`day`, `week`, `month` or `year`; default `week`) holding `day` (default today; a later day is refused):

- `enabled`, `timezone`, `today`, `period`, `start` and `end` (the whole calendar period), and `by` (`day`, or `month` for a year). With hubs, `qso_quiet_seconds` too, and `longest_qsos`: `{hub: [{"started", "seconds"}]}`, each hub's 10 longest QSOs that started in the period, longest first, with `started` on the site's clock, such as `2026-12-07T19:45:00-07:00`.
- `current` and `previous`: the same shape as [`/api/totals`](last-heard.md#api) (`from`, `to`, `by`, `periods`, `total`). `current.to` is today while the period is running.
- `talkers`: `{"enabled": false}` with connection history off, else `{"enabled": true, "keep_days", "nodes": {node: [{"remote", "desc", "class", "sessions", "keyups", "talk_seconds"}]}}`.

- `runs`, for a logged-in user on a site with node roles: `[{"name", "node", "target", "planned_start", "planned_end", "linked", "dropped", "first_keyup", "last_keyup", "repeaters", "outside_talkers", "unanswered", "settled"}]`, the runs of each scheduled link together, newest first. Times are on the site's clock, and the key-up times are `null` for a run with none. `repeaters` is `[{"node", "keyups", "kerchunks", "talk_seconds"}]`, and `settled` is false while the figures may still change. For anyone else the key is absent.

With the page off (or Last heard off), the reply is `{"enabled": false}`. It is open to someone who isn't logged in unless `public = none` (`limited` keeps it open).
