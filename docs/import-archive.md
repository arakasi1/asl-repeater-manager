# Import app_rpt's activity logs

The dashboard only counts what happens while it runs. If your nodes logged their activity before it was installed, `import-archive` brings those days into the [daily totals](last-heard.md#daily-totals) (so the [Stats](stats.md) page covers them too), [connection history](connection-history.md) and [Last heard](last-heard.md).

app_rpt writes the activity log when `archivedir` is set in `rpt.conf` (with `archiveaudio = no` for text only): one file per node per day, `<archivedir>/<node>/YYYYMMDD.txt`, with lines like `20261202093015,RXKEY,MAIN`.

## Running it

The import writes to the dashboard's stores, so stop the service first, and run it as the service's user (`smelite` on a package install):

```bash
sudo systemctl stop sm-elite
cd /usr/share/sm-elite
sudo -u smelite python3 -m smelite import-archive /var/spool/asterisk/monitor --config /etc/sm-elite/smelite.ini --dry-run
sudo -u smelite python3 -m smelite import-archive /var/spool/asterisk/monitor --config /etc/sm-elite/smelite.ini
sudo systemctl start sm-elite
```

- **Dry run first:** `--dry-run` reads everything and prints what it would import, node by node, and writes nothing. It only reads the stores, so it may run while the service is up.
- **After an upgrade, start the service once first:** it brings the daily totals up to date. The import refuses totals left by an older version (exit 1), in a dry run too, and changes nothing.
- **The service must be stopped:** an import refuses to run while the service (or another import) holds the stores, and says so. While an import runs, the service waits for it to finish before it starts.
- **Run it as the data folder's owner:** the import refuses to run as anyone else (root included), since files it created would be unreadable to the service.
- **Leave Asterisk running:** with connection history on, the import reads today's allowlists from Asterisk over AMI, as the service does, to tell Members from Visitors ([below](#what-the-logs-cant-tell)).
- **Logs from several machines:** the import reads one folder, with a subfolder per node. Copy each node's folder from its own machine into one folder (for example with `scp -r`), and make sure the service's user can read it.

## What it imports

- **Each node's own receiver:** every `RXKEY,MAIN` to `RXUNKEY,MAIN` is counted into that node's key-ups or kerchunks, and its talk time, for the day it started, by the same kerchunk rule as live counting (`[history] kerchunk_seconds`; with node roles, only repeaters have kerchunks). A hub that has a receiver of its own gets that receiver's key-ups only, until a [recount](#recounting-past-days-qsos) counts everything it heard.
- **Links, into connection history:** with `[sessions] enabled = yes`, each link becomes a session, from its connect (`LINK` when the far end called in, `LINKTRX`, `LINKMONITOR` or `LINKLOCALMONITOR` when the node dialed out) to its `LINKDISC`. Its key-ups and talk time are the key-ups logged from that far end (`RXKEY,<far end>` to `RXUNKEY`) while it was up. App users keep their callsigns as logged. A link between two of the dashboard's nodes is kept once, on the hub end (or the node first in `nodes.ini`), as live; it's read from that node's logs, so without them it isn't imported. Each session is classed by the live rule (Club, Partner, Linked, Member or Visitor; see [Class](connection-history.md#class)) and counted by class in the daily totals, as live sessions are. With connection history off, no sessions are imported and no allowlists are read.
- **Key-ups, into Last heard:** each node's own key-ups, and its key-ups from links, with their length, as the live dashboard records them, so Last heard shows each transmission with the nodes that heard it. With node roles, a key-up from a link carries that link's class, like live ones. With `[history] enabled = no`, none are imported.
- **Only the days before the dashboard's own records:** for each node and each store, the import fills only days before the first day that store holds for the node (`--window`, [below](#filling-part-of-a-day), fills part of a day), and never today (the service recounts today's totals from Last heard when it starts). The first day is the first day with key-ups, kerchunks or talk time for the totals (an earlier session count doesn't move it: a link that was up for days when the service started counts its session on the day it connected), the day the first session connected for connection history, and the first key-up for Last heard. A node a store has nothing for gets every day before today. Running the import again changes nothing.
- **Only what the service would keep:** sessions and key-ups older than `[sessions] keep_days` and `[history] keep_days` are left out, since the service would remove them as soon as it starts. The report counts them.
- **Only the dashboard's nodes:** logs of nodes the dashboard doesn't watch are left out, and the report lists them.
- **Not imported:** air time (a separate [`--tx`](#transmitter-time-from-the-logs) run fills it), and what a hub heard from its links (its other key-ups and kerchunks) and its QSOs. Once the import has filled Last heard, [`--recount`](#recounting-past-days-qsos) counts those from it. Other events app_rpt logs (DTMF, TELEMETRY and the rest) are skipped, and the report counts them by name. Lines that can't be read are skipped and counted.

A live session's start is the time of the poll that first saw the link, less the link's own timer, so a link that was already up when the dashboard started (a hub's permanent link to a repeater, say) dates that node's first session back to when the link came up. Connection history on that node is then filled only up to that day. [`--window`](#filling-part-of-a-day) fills the hours the plain import leaves out.

## Filling part of a day

The import fills only whole days before each store's first record. When the dashboard started recording partway through a day, the hours before that are left empty, and a link that was already up when it started pulls connection history's first day back further still (see above). `--window FROM..TO` fills connection history and Last heard between two times, part of a day included, and skips what the stores already hold:

```bash
sudo systemctl stop sm-elite
cd /usr/share/sm-elite
sudo -u smelite python3 -m smelite import-archive /var/spool/asterisk/monitor --window 2026-12-04..2026-12-07T10:30 --config /etc/sm-elite/smelite.ini --dry-run
sudo -u smelite python3 -m smelite import-archive /var/spool/asterisk/monitor --window 2026-12-04..2026-12-07T10:30 --config /etc/sm-elite/smelite.ini
sudo -u smelite python3 -m smelite import-archive --recount 2026-12-04..2026-12-07 --config /etc/sm-elite/smelite.ini
sudo systemctl start sm-elite
```

- **Run the plain import first:** it fills the whole days before each node's first record, daily totals included. A window that reaches before a node's first stored day moves that day earlier, so a plain import run afterward fills less.
- **The window:** FROM and TO are each a day (`2026-12-04`) or a local time to the minute or second (`2026-12-07T10:30`), in `[history] timezone` (`--timezone` is only for the logs' own times). A day as FROM starts at its midnight; a day as TO runs to the end of that day. The window includes FROM and stops just before TO. On a day the clocks change, a time that occurs twice is read as its first occurrence, and a time that doesn't exist is read by the clock before the change (`02:30` on the spring-forward day is `03:30`). Either end may be left open: `--window 2026-12-04..` runs up to today, and `--window ..2026-12-07T10:30` from the start of the logs.
- **What it fills:** sessions that connected inside the window, and key-ups that started inside it (each node's own receiver and its links), as the plain import reads them. Sessions are classed and counted by class in the daily totals on the day they connected, as the plain import counts them. `--map`, `--timezone` and `[sessions]`/`[history] keep_days` apply as usual.
- **Already stored is skipped:** a key-up is skipped when Last heard holds one on the same node from the same source (its own receiver, or the same far end) whose time overlaps it, give or take 2 seconds. The logs have whole seconds, and app_rpt often logs a link's key-up several seconds after the dashboard saw it start, while the ends agree. A session is skipped when connection history holds one on the same node with the same far end whose time overlaps it; a session the service left open counts as still running, so a live session that dates back to when its link came up covers the logs' copy of that link.
- **Short link key-ups:** the dashboard doesn't record every key-up from a link that lasts a second or less, so the logs can hold some it never stored. Those are added.
- **Daily totals are left alone:** a window run never writes key-ups, kerchunks or talk time, on any day, since a window may cover only part of one and a part-day figure would then count as held. Session counts by class are the only totals it adds, for the sessions it adds.
- **Never today:** a window reaching into today is cut short at midnight, and the report says so. The service records today itself.
- **The report:** for each node and day, the sessions (by class) and key-ups (own receiver and from links) to add, and how many were already stored. Then what was outside the window or today, and the window itself. It ends with the `--recount` to run over the days that had anything added, for the hub figures and QSOs.
- **Dry run, repeats and the service:** as with the import, `--dry-run` writes nothing and may run while the service is up; a real run refuses while the service holds the stores. Running it again adds nothing, since everything it added is now stored. It runs on its own: not with `--tx`, `--rename`, `--recount` or `--split`.

## Renumbered nodes

When a node changed number, `--map OLD=NEW,FROM..TO` counts the old number's logs under the new one for the days given (inclusive, days in `[history] timezone`). Leave either end open: `--map 1980=1990,..2026-12-06` maps every day up to 6 December, `--map 1980=1990,2026-12-07..` every day from 7 December, and `--map 1980=1990` every day. Repeat it for several numbers. Each number is mapped once, so two numbers can swap (`--map 1990=1991,..2026-12-06 --map 1991=1990,..2026-12-06`). Two ranges for the same old number may not overlap.

## Moving a node's history to its new number

`--map` only changes how the logs are read. When a node the dashboard already watched gets a new number, `--rename OLD=NEW` moves the history the dashboard holds for it to the new number, so the renumbered node keeps its past. It runs on its own, with no log folder:

```bash
sudo systemctl stop sm-elite
cd /usr/share/sm-elite
sudo -u smelite python3 -m smelite import-archive --rename 1991=1992 --config /etc/sm-elite/smelite.ini --dry-run
sudo -u smelite python3 -m smelite import-archive --rename 1991=1992 --config /etc/sm-elite/smelite.ini
# change 1991 to 1992 in nodes.ini (and anywhere else below), then:
sudo systemctl start sm-elite
```

- **What moves:** every record kept under the old number, in the node's column and wherever it's the far end. That covers the daily totals (key-ups, kerchunks, talk and air time, QSOs it took part in with each one's length, its sessions by class, and the [timeline marks](stats.md#the-activity-timeline) of no-replies and kerchunks on it or from it), Last heard (its own key-ups, and its key-ups heard on other nodes), and connection history (sessions on it, and its links into other nodes). [Scheduled actions](schedule.md) on the node, or with it as the target, and its [failure flag](fork-features.md#failure-flag-for-scheduled-actions) move too, as do [scheduled links](scheduled-links.md) of it or to it, with any run in progress and the [summaries of past runs](scheduled-links.md#what-was-heard-during-each-run). Sessions still open under the old number end at the last poll that saw them, since that number's links are over. The old number's last air-time reading is dropped, as the new number's counters are its own.
- **What stays:** the action log keeps the number each action was taken on. Users' node limits, favorites and `nodes.ini` are settings, so change them yourself. A scheduled action is skipped while its owner is limited to the old number.
- **When the new number already has records** (the service ran under it before the rename, or an action or a scheduled link is already set on or to it), the rename refuses unless you add `--merge`. With `--merge`, the old number's key-ups and sessions join the new number's, and on days both numbers have daily totals the counts and times are added together; for the longest QSO and the most outside talkers, the higher of the two is kept. A QSO whose length both numbers kept keeps the longer one, and a timeline mark both numbers hold is kept once. A scheduled link's run with key-ups on both numbers adds them together. Of two failure flags, the newest shows. The report lists the days that merged.
- **Totals from an older version** are refused until the service has started once and converted them, since the old counts and the new ones don't add up.
- **Dry run:** `--dry-run` prints the rows it would move from each store, and what the new number already has, and writes nothing. A refused rename exits 1 in a dry run too.
- **Safe to repeat:** once the old number has no records, running it again moves nothing.
- **With an import:** run them one after the other, either way round. After the rename, import the logs with `--map 1991=1992` so the old number's logs count under the new one too.

## Recounting past days' QSOs

The service recounts only today from Last heard (when it starts). `--recount` recounts the past days: their hub figures (key-ups and kerchunks heard directly, their length, outside talkers), QSOs and unanswered key-ups (those of repeaters in no hub too), and the marks on the [Stats page's timeline](stats.md#the-activity-timeline), from the Last heard rows still stored. Use it for:

- **Days counted before QSO lengths were kept** (before 0.2.24+fork12): they have no typical QSO length. A recount keeps each QSO's length.
- **Days counted while kerchunks still kept a QSO going:** a kerchunk between two calls could make one QSO of them, or lengthen one. A recount leaves kerchunks out, as [live counting](last-heard.md#qsos) now does.
- **Days from before unanswered key-ups were counted:** the Stats page shows a dash for their No reply. A recount counts [them](last-heard.md#unanswered-key-ups).
- **Days from before no-replies and kerchunks were kept with their times:** the Stats page's timeline has their QSOs but no marks, and says "No detail before" the first day that has them. A recount fills in each day's no-replies and kerchunks, as live counting would have kept them, so the timeline has marks as far back as Last heard goes: `[history] keep_days` (90 days by default). A recounted day's marks replace those already kept, so a second recount gives the same ones.
- **Days filled by the import:** they have each node's key-ups but no hub figures. Recount them after the import.

Like the rename, it runs on its own, with no log folder:

```bash
sudo systemctl stop sm-elite
cd /usr/share/sm-elite
sudo -u smelite python3 -m smelite import-archive --recount --config /etc/sm-elite/smelite.ini --dry-run
sudo -u smelite python3 -m smelite import-archive --recount --config /etc/sm-elite/smelite.ini
sudo systemctl start sm-elite
```

- **Which days:** every day from the first day Last heard holds to yesterday. `--recount FROM..TO` narrows it, with the same days as `--map` (either end may be left open: `--recount 2026-12-01..`). Today is left to the service.
- **What it recounts:** each day is counted the way the service counts today, with the same `[history] qso_quiet_seconds` and `kerchunk_seconds`, and the evening before to see whether the first traffic goes on from the day before. A QSO counts on the day it started, so one going on past midnight is followed into the next day, as live counting does. So is a key-up just before midnight, in case it was answered after it.
- **What stays as stored:** key-ups and kerchunks of every node that isn't a hub, and each node's talk time (an imported day took them from the full activity logs, which may hold more than Last heard), air time, and sessions by class. So do the records of nodes no longer in `nodes.ini`.
- **Days left alone:** a day with no Last heard rows, so a day whose rows were pruned is never zeroed, and the oldest days, those starting more than `[history] keep_days` ago, since pruning may have removed their morning. The report names both.
- **The report:** one line for each day that changes, before and after, for example `2026-12-11 Hub: 140 key-ups, 12 kerchunks, 9 QSOs, 11 unanswered → 140 key-ups, 12 kerchunks, 8 QSOs, 13 unanswered`, then how many days were recounted and how many changed. A day whose unanswered key-ups weren't counted has none before the arrow, and changes even when it turns out to have had none. A day whose marks change says so too, for example `timeline marks: none kept → 3 no-replies, 12 kerchunks` for a day from before they were kept (a day with none gains `0 no-replies, 0 kerchunks`, so the timeline knows it has none); the count includes those of repeaters in no hub, which no timeline shows. Running it again reports nothing to change.
- **Dry run and the service:** as with the import, `--dry-run` prints the report and writes nothing, and may run while the service is up; a real run refuses while the service holds the stores. Both read the stores as they are, so a store left by an older version, which the service hasn't brought up to date yet, is refused (exit 1): start the service once first.
- **Without node roles** there are no hubs, so there are no QSOs or hub figures to recount: it says so and changes nothing. A site with repeaters and no hubs gets its repeaters' unanswered key-ups.

## Splitting a node that served as repeater and hub

A repeater can stand in as the hub for a while, until the hub's own machine is built. Its days then hold the hub's traffic too: imported under the repeater's number, or recorded live as the repeater, everything the hub heard counts on the repeater. `--split H=R,FROM..TO` (hub first) shares those days out the way the dashboard records a repeater sitting on its hub. Like the rename, it runs on its own, with no log folder:

```bash
sudo systemctl stop sm-elite
cd /usr/share/sm-elite
sudo -u smelite python3 -m smelite import-archive --split 1993=1991,2026-12-02..2026-12-06 --config /etc/sm-elite/smelite.ini --dry-run
sudo -u smelite python3 -m smelite import-archive --split 1993=1991,2026-12-02..2026-12-06 --config /etc/sm-elite/smelite.ini
sudo -u smelite python3 -m smelite import-archive --recount 2026-12-02..2026-12-06 --config /etc/sm-elite/smelite.ini
sudo systemctl start sm-elite
```

- **Which nodes:** the hub must have `role = hub` in `nodes.ini` and the repeater `role = repeater`; otherwise it refuses (exit 1), so a site without roles, or the two numbers the wrong way round, changes nothing.
- **Which days:** the days are required, with the same syntax as `--map`; either end may be left open (`2026-12-02..`), and then the days run to the repeater's last (or from its first) record. A day starts at midnight in `[history] timezone`. A key-up counts on the day it started, a session on the day it connected.
- **Last heard:** the repeater's own receiver stays on it, with a copy on the hub as a key-up from the repeater. Its other key-ups move to the hub, each leaving a key-up from the hub on the repeater, with the same times. Key-ups from the repeater heard on other nodes become key-ups from the hub.
- **Connection history:** sessions on the repeater move to the hub, and sessions on other nodes with the repeater at the far end take the hub instead. A session between the repeater and the hub themselves stays where it is.
- **Classes:** moved key-ups and sessions keep the class they were stored with, so a Member stays a Member (a split reads no allowlists). The rows that now have the repeater or the hub at the far end are Club, or Partner for a node with an operator tag.
- **Daily totals:** the session counts by class follow the sessions, day by day: taken off the repeater (never below nothing) and added to the hub. The hub's count goes up by one for each session that moves, even where the repeater's stored count was already nothing. The repeater's key-ups, kerchunks, talk and air time stay as stored, since they were its own receiver's and transmitter's.
- **Afterward:** the hub has no hub figures or QSOs for those days yet. The report ends with the `--recount` to run, which counts them from the new Last heard rows, along with the QSOs the repeater took part in. Today is left to the service, which recounts it when it starts.
- **When the hub already has records on those days** (key-ups, sessions or daily totals), it refuses unless you add `--merge`. With `--merge`, the repeater's share joins the hub's records and the session counts are added to the hub's. A key-up the hub already holds is matched only by its exact start and end (a copy of the repeater's own key-up is left out when the hub has one from the repeater with the same times), so key-ups the hub recorded live on the same days aren't matched against the repeater's, and a transmission both recorded shows twice on the hub. Split only the days the hub didn't record itself.
- **The report:** for each day, what moves and what is added, then the total. It names the days with nothing on the repeater (skipped) and the days already split: those with nothing left to move but with the repeater's records, or what a split leaves on the hub. A day the hub recorded itself, with nothing of the repeater's, is named already split too.
- **Dry run and the service:** as with the rename, `--dry-run` prints the report and writes nothing, and may run while the service is up; a real run refuses while the service holds the stores, and changes every store at once.
- **Safe to repeat:** a split leaves only the repeater's own key-ups and those from the hub on it, so running it again finds nothing to do and changes nothing.

## Transmitter time from the logs

The import leaves air time out, so a day it filled shows no transmitter time ("TX time" on a repeater tile, air time on the Stats page). `--tx` fills it from the same logs, as a run of its own: it reads only the transmitter's events and writes nothing else.

```bash
sudo systemctl stop sm-elite
cd /usr/share/sm-elite
sudo -u smelite python3 -m smelite import-archive /var/spool/asterisk/monitor --tx --config /etc/sm-elite/smelite.ini --dry-run
sudo -u smelite python3 -m smelite import-archive /var/spool/asterisk/monitor --tx --config /etc/sm-elite/smelite.ini
sudo systemctl start sm-elite
```

- **What it counts:** each `TXKEY,MAIN` to `TXUNKEY,MAIN`, the node's own transmitter keyed for any reason (local repeat, link audio, IDs, telemetry), added up into its air time for the day the key started. A key going on past midnight counts whole on that day. `TXKEY` toward a link (`TXKEY,<far end>`) isn't the node's transmitter and is skipped. The logs give whole seconds, so each key is off by up to a second.
- **Which days:** only a day and node with no air time stored. A figure the service counted is never changed, even for a day it only partly counted, and neither is today, which the service counts. `--tx FROM..TO` narrows it, with the same days as `--map` (either end may be left open). The days are in `[history] timezone`.
- **The rest is as for the import:** `--map` and `--timezone` apply (a key's number is mapped on the day it started), nodes the dashboard doesn't watch are left out, and keys still open at a `STARTUP` or where the logs end aren't counted. The folder may go before or after `--tx`.
- **The report:** each node's air time to add, a line per day with its time and how many keys it took, then the days left alone (air time already stored, today, or outside the days given), the nodes left out and the keys not counted.
- **Dry run and repeats:** `--dry-run` prints the report and writes nothing, and may run while the service is up; a real run refuses while the service holds the stores. Both read the stored air time as it is, so a totals store left by an older version is refused (exit 1): start the service once first. Running it again adds nothing, since the days it filled now hold air time.

## How exact it is

- **Whole seconds:** app_rpt logs times to the second, so an imported key-up's length is off by up to a second. A key-up of 1.4 s may be logged as 1 s or 2 s, so the kerchunk count near `kerchunk_seconds` is rougher than the live count.
- **Time zone:** the logs are in the node's local time. The import reads them in `[history] timezone` (the system's zone when blank); give `--timezone America/Denver` when the logs came from a machine in another zone.
- **Restarts:** app_rpt logs `STARTUP` when it starts. A key-up still open at a `STARTUP` has no logged end, so it isn't counted. Neither is one still open where the logs end, an unkey without a key-up, or a second key-up logged before the first one's unkey (the first is kept). The report counts each.

## What the logs can't tell

The import gives each imported link the class the live dashboard would have, as far as the logs allow:

- **Who dialed:** read from which event opened the link: `LINK` is logged when a call comes in to the node, `LINKTRX` and the monitor events when a call the node placed is answered. A link that was already up when the logs begin has no connect logged, so it isn't a session (the report counts its disconnect). Its key-ups are in Last heard, with a class only where who dialed doesn't change it: Club or Partner, or on a node that isn't a hub or repeater.
- **Who was a Member that day:** app_rpt doesn't log the allowlists. The import reads today's, over AMI from the same nodes as the live dashboard (the hubs without an `operator` tag; with no hubs, every node but a partner's), and the report names them. Someone added since then reads Member on the earlier days too, and someone removed since then reads Visitor. A list that can't be read makes no Members, and the report says so.
- **When a link ended at a restart:** app_rpt logs no disconnect when Asterisk stops, so a link still up at a `STARTUP` ends at the `STARTUP`. That runs a little long when the node was off for a while.
- **Short drops:** app_rpt redials a dropped outgoing link without logging it, and logs a second `LINK` when a new call replaces an incoming link, so each of those is one session.
- **Links still up where the logs end** have no end yet, so they aren't imported; the service holds them if they're still up. `LINKFAIL` (a link that never connected) is never a session. The report counts both.
- **Addresses:** the logs hold no IP address, so imported sessions have no IP or ISP.
- **Names:** descriptions come from the node directory as it is today (the saved `astdb.txt` and your private file; the import never fetches it).

## Options

| Option | Meaning |
| --- | --- |
| `<folder>` | app_rpt's `archivedir`, or a copy of it: one subfolder per node (left out with `--rename`, `--recount` and `--split`) |
| `--config PATH` | the dashboard's `smelite.ini` (as for the service: `SMELITE_CONFIG`, then `config/smelite.ini`, then `/etc/sm-elite/smelite.ini`) |
| `--map OLD=NEW[,FROM..TO]` | count a node number's logs under a new number, for the days given; repeatable |
| `--timezone ZONE` | the zone the logs' times are in (default: `[history] timezone`, else the system's) |
| `--dry-run` | print what would be imported (or renamed, or recounted) and write nothing |
| `--rename OLD=NEW` | move a renumbered node's history in the stores to its new number; on its own, without a folder or `--map` |
| `--merge` | with `--rename` or `--split`: add the history to the new number's (or the hub's) own records when it has some |
| `--recount [FROM..TO]` | recount past days' hub figures, QSOs, unanswered key-ups and timeline marks from Last heard: every day it holds up to yesterday, or the days given; on its own, without a folder, `--map`, `--rename` or `--merge` |
| `--split H=R,FROM..TO` | share out the stored days a node served as repeater R and hub H at once: R keeps its own receiver, H takes the rest; on its own, without a folder or `--map` |
| `--tx [FROM..TO]` | with a folder: fill each node's transmitter time from the logs, for days that have none (every day, or the days given); nothing else is imported |
| `--window FROM..TO` | with a folder: fill connection history and Last heard between two times (days, or local times like `2026-12-07T10:30`), part of a day included, skipping what the stores hold; daily key-up totals are left alone |

The exit code is 0 when done, 1 when refused (stores in use, wrong user, a rename onto a number with records and no `--merge`, a store from an older version that the service has yet to convert, or a split whose roles don't fit or whose hub has records and no `--merge`), and 2 for bad options or a missing folder or config.
