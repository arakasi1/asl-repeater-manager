# Scheduled links

On a site with [node roles](fork-features.md#node-roles-labels-and-hub-membership), a scheduled link takes a node somewhere for a set time and then puts it back: a weekly net, for example. Open **Scheduled links…** from a hub card's **More** menu or a repeater tile's **⋯** menu. The dialog opens with that node picked.

Each one has a name, a node, where to link it, a start and an end, and the days it repeats on or a single date. It can link:

- one of your hubs to an outside node, or to another of your hubs;
- a repeater or a partner hub into one of your hubs, or to an outside node. A repeater with `control = hub` can only go into a hub, as with Move.

## What happens

- **At the start** the node is moved or linked as [Move and Link to](fork-features.md#manager-verbs-move-add-remove-disconnect-undo) do it. The new link comes up first, then every link the node had dialed out is dropped. Links dialed into it stay. If the new link is refused or doesn't come up, the node stays where it was.
- **At the end** the scheduled link is dropped, and then the old links are made again as they were: transceive or monitor, permanent or not. The node is alone for a moment in between, so it is never in two hubs at once. A node that had no link before has none again.
- **Already there at the start?** Nothing is sent, and the end leaves that link alone. If the node is linked to its target in some other way (as a monitor, or while it is in another hub too), nothing is sent either, and after 2 minutes the start is skipped with a message that says how.
- **Moved by hand during the window?** It stays where it was put.
- **An old link that doesn't come up** doesn't keep the node on the target. It is made anyway, and a permanent one keeps trying.
- An end that is refused, or whose node isn't answering, is tried again every 10 seconds for up to 12 hours.
- An old link is not made again if it would now close a loop between your hubs, if its partner hub has joined another hub since, or if someone has linked the node elsewhere as well.

While a hub or repeater is out on a scheduled link to an outside node, people who are logged in see its name in place of **Linked** on the hub's row, and on the repeater's tile. Anyone else sees **Linked**.

A net made of several links is several scheduled links. Give them the same name, days and times, and the dialog lists them under one heading. Each keeps its own **Edit**, **Pause** and **Remove**.

## What is next, on the hub card

Each hub card shows the next scheduled link on that hub: "Next: Sunday Evening Net, Sun Dec 20, 19:45 MST". It counts the ones where the hub dials out and the ones that bring a node into it, so a link between two of your hubs is on both cards. A repeater's link to an outside node is on no hub's card. Paused ones don't count. If two start at the same time, the first by name shows.

**Visitors see it too.** Everyone who may watch the network gets the name and the start time, including people who aren't logged in with `public = read` or `limited`. So choose a name you would publish; the dialog says so under **Name**. The server sends them nothing else: not the nodes, the owner, the end, or whether a run worked. With `public = none`, nobody gets it until they log in.

The line says what starts next, not what is on now. From the minute one starts, it shows the one after it, which may be the same one next week. It changes by itself on open pages: at once when someone adds, edits, pauses, resumes or removes one, and within 10 seconds of a start.

## Times

- Times use the clock and time zone of the machine the dashboard runs on, shown at the top of the dialog. Each scheduled link shows its next run, and the hub cards use the same clock.
- The dashboard looks every 10 seconds, so a start or an end can be up to 10 seconds late.
- An end earlier than the start is on the next day. The days are the days it starts: Sunday 23:00 to 01:00 ends on Monday.
- When the clocks change, starts and ends follow the [Schedule](schedule.md) dialog's rules. A window that lies wholly inside the skipped hour doesn't run that day.
- If the dashboard isn't running at the start, the start is skipped, unless it is back within 2 minutes. If it stops during the window, it carries on when it is back, and does the end even if that time has passed.
- A one-time link turns itself off as it starts. Edit it to give it a new date.

## What is refused

Saving or resuming one is refused, with a message that names the other, when:

- it overlaps another scheduled link of the same node. One that starts as another ends is fine, and so are several nodes joining one hub at the same time. A partner hub sits in one hub at a time, so linking one of your hubs to it counts as its own link too;
- it would make a loop between your hubs together with others at the same time;
- it would start while an earlier run on the same node is still going.

Paused ones don't count until they are resumed.

## Pausing, editing and removing

These never touch a run in progress. It ends at the time it started with, and the node is put back. To end it sooner, move the node by hand.

- **Pause** keeps it without running it. Windows that pass while it is paused are not reported as missed.
- **Edit** changes it from the next start, and turns it on again.
- **Remove** asks first.

## Who may

- Operators and admins, for what they could do themselves with Move and Link to: the account must be allowed on the node, and on the target if it is one of yours. Saving, editing and resuming all check this.
- It runs with the permissions its owner has when it starts. The owner is whoever added or last edited it. If they have lost access, or may not control a hub the node would leave, the start is skipped. Resuming checks the owner too, and doesn't change who it is.
- The end always runs, so a node isn't stranded when its owner loses access during the window.
- Operators see the scheduled links of the nodes they may control, at either end. Admins see all of them.

## When something goes wrong

Every start, end and restored link is in the [action log](action-log.md) as `scheduled link start`, `scheduled link end` or `scheduled link restore`, with the commands sent and the reason for any failure. A start that failed or was skipped, an end that has to be tried again, and an old link that didn't come back put a [**⚠**](fork-features.md#failure-flag-for-scheduled-actions) on the node's hub card or repeater tile. Clicking it opens this dialog.

Scheduled links are kept in `scheduled_links.db`. They are in the accounts part of a [settings backup](backup.md). Restoring one never brings back a run that was in progress when it was made, and leaves a run in progress now alone.
