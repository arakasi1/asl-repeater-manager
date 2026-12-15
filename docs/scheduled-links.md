# Scheduled links

On a site with [node roles](fork-features.md#node-roles-labels-and-hub-membership), a scheduled link takes a node somewhere for a set time and then puts it back: a weekly net, for example. Open **Scheduled links…** from a hub card's **More** menu or a repeater tile's **⋯** menu. The dialog opens with that node picked.

Each one has a name, a node, where to link it, a start and an end, and the days it repeats on or a single date. It can link:

- one of your hubs to an outside node, or to another of your hubs;
- a repeater or a partner hub into one of your hubs, or to an outside node. A repeater with `control = hub` can only go into a hub, as with Move.

## What happens

- **At the start** the node is moved or linked as [Move and Link to](fork-features.md#manager-verbs-move-add-remove-disconnect-undo) do it. The new link comes up first, then every link the node had dialed out is dropped. Links dialed into it stay. If the new link is refused or doesn't come up, the node stays where it was.
- **At the end** it [waits for a pause](#the-end-waits-for-a-pause), so it doesn't cut a conversation short. The scheduled link is dropped, and then the old links are made again as they were: transceive or monitor, permanent or not. The node is alone for a moment in between, so it is never in two hubs at once. A node that had no link before has none again.
- **Already there at the start?** Nothing is sent, and the end leaves that link alone. If the node is linked to its target in some other way (as a monitor, or while it is in another hub too), nothing is sent either, and after 2 minutes the start is skipped with a message that says how.
- **Moved by hand during the window?** It stays where it was put.
- **An old link that doesn't come up** doesn't keep the node on the target. It is made anyway, and a permanent one keeps trying.
- An end that is refused, or whose node isn't answering, is tried again every 10 seconds for up to 12 hours.
- An old link is not made again if it would now close a loop between your hubs, if its partner hub has joined another hub since, or if someone has linked the node elsewhere as well.

While a hub or repeater is out on a scheduled link to an outside node, people who are logged in see its name in place of **Linked** on the hub's row, and on the repeater's tile. Anyone else sees **Linked**.

A net made of several links is several scheduled links. Give them the same name, days and times, and the dialog lists them under one heading. Each keeps its own **Edit**, **Pause** and **Remove**.

## The end waits for a pause

From its end time, a scheduled link ends as soon as one of these is true:

1. **A pause:** nobody has keyed up on the hub for 2 minutes. If it has been that quiet already, it ends at the end time.
2. **A local pause:** after 10 minutes without a pause, only local key-ups count, so an outside net that keeps talking doesn't hold your node. It ends once there have been none for 2 minutes, which can be at once.
3. **Something else is about to start:** 1 minute before the next scheduled link, or a scheduled action that changes links, on the same hub or node, so that it finds the links put back. Only ones that are on count. Plays and commands don't. Two links that each join two of your hubs count as related too, since together they could make a loop.
4. **The limit:** 60 minutes after the end time, whoever is talking.

Which key-ups count depends on what is linked:

| Linked | The hub, for the first 10 minutes | Local, after that |
| --- | --- | --- |
| A repeater to one of your hubs | everything heard on that hub | the repeater's own receiver |
| A repeater to an outside node | everything the repeater hears | the repeater's own receiver |
| One of your hubs to an outside node | everything heard on your hub | everything except what comes from that outside node |
| A partner hub to one of your hubs | everything heard on either hub | everything the partner hub hears except what comes from your hub |
| One of your hubs to a partner hub | everything heard on either hub | everything your hub hears except what comes from the partner hub |
| One of your hubs to another | everything heard on either hub | the same: your own people are on both sides |

- Kerchunks don't count. While someone is keyed it can't be told yet whether it is a kerchunk, so the end waits until they let go; if it was one, the pause goes on as if it hadn't happened.
- **One ends as another starts:** when the next scheduled link or action on the node or hub starts at the end time itself, there is no time to wait. The end goes at once, and then the other one starts.
- **After a restart** the 10 and 60 minutes still run from the end time. The 2 minutes of quiet start again, since nobody was listening. A node that stopped answering is not taken for a quiet one either.
- A node that was already on its target, or was moved by hand, has nothing to drop, so it doesn't wait.
- The key-ups are heard with no page open. With Last heard turned off, the dashboard polls the hubs and repeaters for this only from shortly before an end until it is done.

The times are settings, in minutes, in `smelite.ini`:

```ini
[scheduled_links]
; How long nobody may have keyed up before the end goes ahead.
end_pause_minutes = 2
; How long after the end time only local key-ups count.
end_local_minutes = 10
; How long after the end time it goes whoever is talking.
end_limit_minutes = 60
```

They can be fractions, such as `1.5`. A value that isn't a number above 0 is ignored with a warning in the log.

## What is next, on the hub card

Each hub card shows the next scheduled link on that hub: "Next: Sunday Evening Net, Sun Dec 20, 19:45 MST". It counts the ones where the hub dials out and the ones that bring a node into it, so a link between two of your hubs is on both cards. A repeater's link to an outside node is on no hub's card. Paused ones don't count. If two start at the same time, the first by name shows.

**Visitors see it too.** Everyone who may watch the network gets the name and the start time, including people who aren't logged in with `public = read` or `limited`. So choose a name you would publish; the dialog says so under **Name**. The server sends them nothing else: not the nodes, the owner, the end, or whether a run worked. With `public = none`, nobody gets it until they log in.

The line says what starts next, not what is on now. From the minute one starts, it shows the one after it, which may be the same one next week. It changes by itself on open pages: at once when someone adds, edits, pauses, resumes or removes one, and within 10 seconds of a start.

## Times

- Times use the clock and time zone of the machine the dashboard runs on, shown at the top of the dialog. Each scheduled link shows its next run, and the hub cards use the same clock.
- The dashboard looks every 10 seconds, so a start can be up to 10 seconds late, and an end up to 10 seconds after its pause has come.
- An end earlier than the start is on the next day. The days are the days it starts: Sunday 23:00 to 01:00 ends on Monday.
- When the clocks change, starts and ends follow the [Schedule](schedule.md) dialog's rules. A window that lies wholly inside the skipped hour doesn't run that day.
- If the dashboard isn't running at the start, the start is skipped, unless it is back within 2 minutes. If it stops during the window, it carries on when it is back, and does the end even if that time has passed, after [a pause](#the-end-waits-for-a-pause).
- A one-time link turns itself off as it starts. Edit it to give it a new date.

## What is refused

Saving or resuming one is refused, with a message that names the other, when:

- it overlaps another scheduled link of the same node. One that starts as another ends is fine, and so are several nodes joining one hub at the same time. A partner hub sits in one hub at a time, so linking one of your hubs to it counts as its own link too;
- it would make a loop between your hubs together with others at the same time;
- it would start while an earlier run on the same node is still going.

Paused ones don't count until they are resumed.

## Pausing, editing and removing

These never touch a run in progress. It ends as it would have, by the end time it started with, and the node is put back. To end it sooner, move the node by hand.

- **Pause** keeps it without running it. Windows that pass while it is paused are not reported as missed.
- **Edit** changes it from the next start, and turns it on again.
- **Remove** asks first.

## What was heard during each run

Every finished run keeps a summary. Everyone who is logged in finds them under **Scheduled links** on the [Stats page](stats.md#scheduled-links), so this Sunday reads beside last Sunday. Each holds:

- when the link was up, and the planned times if they differ;
- the start of the first key-up and the end of the last;
- key-ups, kerchunks and RX time on each repeater;
- how many different outside nodes talked;
- how many key-ups went [unanswered](last-heard.md#unanswered-key-ups).

**Key-ups, not people.** A repeater's receiver can't tell who is talking, so nothing can say how many of your users took part. What is counted is how often each repeater was keyed. In the same way, a net you link to comes in through one node, so everyone on it is one outside talker.

**What counts** is what was heard:

| Linked | Counted |
| --- | --- |
| a hub to an outside node | everything heard on the hub |
| a hub to another of your hubs | everything heard on either |
| a repeater into a hub | everything heard on that hub, other repeaters there included, and the repeater's own receiver |
| a partner hub into a hub | everything heard on either |
| a repeater to an outside node | everything heard on the repeater |

Only a repeater's own receiver counts as that repeater's. Traffic from the outside node never does. A repeater the dashboard couldn't read has no figures of its own, as in the daily totals.

**From when until when:** from the scheduled link being up until it is dropped, so what the end [waited for](#the-end-waits-for-a-pause) is in it too. A key-up counts when it started in that time, and then whole. An unanswered key-up is judged as on the hub's card, by what came up to 5 minutes (`qso_quiet_seconds`) before and after it, so an answer just after the end still counts as one. On two hubs that were joined, an answer on either hub counts. The figures are final once nobody can answer any more. Until then the page says "still being counted".

**Which runs have one:**

- A start that failed or was skipped has none.
- A node that was already on its target has one, for the planned time.
- A node someone moved by hand is counted until its link was last seen.
- An end that was given up after 12 hours is counted until then, or until the link was last seen.

The figures come from [Last heard](last-heard.md), so they need it on. They include what was heard with no page open and before a restart, but not while the dashboard was stopped. Once counted they are kept for good, like the daily totals, whatever Last heard or the scheduled link itself goes through. No callsign, outside node number or address of anyone who talked is kept with them.

## Who may

- Operators and admins, for what they could do themselves with Move and Link to: the account must be allowed on the node, and on the target if it is one of yours. Saving, editing and resuming all check this.
- It runs with the permissions its owner has when it starts. The owner is whoever added or last edited it. If they have lost access, or may not control a hub the node would leave, the start is skipped. Resuming checks the owner too, and doesn't change who it is.
- The end always runs, so a node isn't stranded when its owner loses access during the window.
- Operators see the scheduled links of the nodes they may control, at either end. Admins see all of them.

## When something goes wrong

Every start, wait, end and restored link is in the [action log](action-log.md) as `scheduled link start`, `scheduled link wait`, `scheduled link end` or `scheduled link restore`, with the commands sent and the reason for any failure. The waits say what they wait for, once when the wait begins and once when only local key-ups count. The first `scheduled link end` says why it went then: the pause it found, or what forced it. A start that failed or was skipped, an end that has to be tried again, and an old link that didn't come back put a [**⚠**](fork-features.md#failure-flag-for-scheduled-actions) on the node's hub card or repeater tile. Clicking it opens this dialog.

Scheduled links are kept in `scheduled_links.db`. They are in the accounts part of a [settings backup](backup.md). Restoring one never brings back a run that was in progress when it was made, and leaves a run in progress now alone. The summaries of past runs are with the daily totals in `totals.db`, in the history part, so either part can be restored without the other.
