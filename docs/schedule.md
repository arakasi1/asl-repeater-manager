# Schedule

Operators open **Schedule** in the control bar to add an action: pick the node, the action (connect, monitor, local monitor, disconnect, disconnect all, play a saved sound, or a command from `commands.ini`), the time, and either the days of the week it repeats on or a single date. A Tuesday net might be a permanent connect to the net's hub at 19:55 and a disconnect at 21:05; a special event net can run once on its date.

On a site with [node roles](features.md#advanced-controls-and-announce-on-hub-menus), the control bar has no Schedule button, and the schedule is for admins only, in the **Schedule** tab of the [Admin page](admin.md). Operators use [Scheduled links…](scheduled-links.md) in each hub's and repeater's menu, which link a node for a set time and put it back, and [schedule messages](announce.md#scheduling-a-message) from Announce. An action an operator added earlier keeps running, but only an admin can see, change or remove it, unless it plays a saved message on a hub or on a repeater's own radio. The exceptions are Disconnect all, Monitor, Local monitor and commands from `commands.ini`, which are skipped when an operator's comes due. Such a site also gets [Link to and Remove from hub](#link-to-and-remove-from-hub).

On every site, admins find the same list and form in Admin's **Schedule** tab. Its **Node** filter shows one node's actions and starts the form on that node, and is kept in the address, so you can bookmark it.

- Times use the clock and time zone of the machine the dashboard runs on, shown above the list. A node on another machine, or in another time zone, doesn't change them.
- Under each action's days and time, the list shows its next run, for example "next: Sun Dec 20, 19:45 MST", on the same clock. A paused action, or a one-time action whose time has passed, shows none.
- Each action runs with the permissions of the user who added or last edited it, at the moment it runs. Removing that user, or limiting them to other nodes, stops their scheduled actions; the last run column then says why it was skipped.
- Operators and admins see and manage the scheduled actions on the nodes they may control, whoever added them. For an admin with no limit to certain nodes that is all of them. On a site with node roles only admins do.
- A node number typed in the control bar's Target is filled in as the form's target when you press Schedule there. The Admin tab is a page of its own, so nothing typed in the control bar or [Advanced controls](features.md#advanced-controls-and-announce-on-hub-menus) is carried over to it.
- Edit loads an action back into the form; saving it turns the action on again and keeps its last run.
- [Messages scheduled in Announce](announce.md#scheduling-a-message) are in the list too, with all their times, their last date and their monthly repeat. One whose message has [blanks](announce.md#blanks-to-fill-in) shows what was filled in. The form has room for one time, no last date, nothing monthly and no blanks, so one with any of those can't be edited here, and a message with blanks isn't among the sounds to pick: Pause, Run now and Remove work, and to change it, remove it and schedule the message again in Announce.
- Pause keeps an action without running it, and Run now runs it once straight away.
- A one-time action pauses itself after it runs. Edit it to give it a new date.
- A Disconnect all on a hub with a [bridge](features.md#a-bridge-leaves-its-hub-while-the-hub-links-out) in it drops the bridge too, each time it runs, and the dashboard leaves it out until someone links it again. So a nightly one takes the talkgroup out of the hub every night. (**Disconnect first** in Advanced controls is different: there the dashboard brings the bridge back.) To end one outside link, schedule a Disconnect from that node instead: it leaves the hub's other links alone, and a bridge that was out for that link comes back.
- An action whose time passes while ASL Repeater Manager is stopped is skipped; it runs again at its next time.
- When daylight saving time starts, actions set in the skipped hour run as the clocks jump forward; when it ends, actions in the repeated hour run once.
- On a site with node roles, an action that fails or is skipped (other than a sound [an outside node would hear, or someone changed while it waited](#what-the-result-says)) puts a **⚠** on its node's hub card or repeater tile, for the admins who may control that node, and for a [scheduled message](announce.md#scheduling-a-message) the operators too. Hover it for the time and the reason, or, as an admin, click it to open the Schedule tab at that node. That clears it for you, and leaves the **⚠** of other nodes; opening the tab with all nodes shown clears them all. Others keep theirs until they open it, and the next failure brings it back. See [Features](features.md#failure-flag-for-scheduled-actions).
- Every run is in the [action log](action-log.md), with its result.

## Link to and Remove from hub

On a site with [node roles](features.md#manager-verbs-link-to-add-remove-disconnect-undo), two more actions do at a set time what the buttons do:

- **Link to** links a repeater or a partner hub to a hub, or to an outside node, and replaces every link it dialed out. The new link is confirmed before the old ones are dropped.
- **Remove from hub** drops the link between a hub and a node in it, like the ✕ on the hub's card. Set it on either of the two. A link between two of your hubs is dropped from the one that dialed it.

Nobody is asked when they run, even when a button would ask first: saving the action is the answer. They leave your Undo alone, so a Link to on the schedule can't be undone with it, and one you made by hand still can. You can schedule only what your account could do with the buttons: both nodes must be ones you may control, and so must every hub a Link to takes the node out of when it runs, or it is skipped. A Link to that can never work is refused when you save it, for example one to an outside node for a repeater whose links are made from the hubs.

While another change to one of its nodes is running, such as another node being linked to the same hub, a Link to or Remove from hub waits its turn for up to 2 minutes, and then goes by the links there are. With **Run now** it doesn't wait and says so.

To link a node somewhere for a while and put it back after, such as for a weekly net, use a [scheduled link](scheduled-links.md) rather than two actions. A scheduled link can also link one of your club hubs, which this Link to can't.

## What the result says

On a site with node roles, each action that changes links reads the node's links before and after:

- **Already in place, nothing sent:** the links were already as the action would leave them, so no command went out and the node didn't announce "already connected" on the air. For a Connect or a Monitor the link must be up in that mode: a monitor link doesn't count for a Connect. For a Link to it must also be the only link the node dialed out. Whether the link is permanent isn't compared, since connecting again wouldn't change it.
- **Done:** the command was sent, and the links were read back as asked.
- **Failed:** the node or its gate refused, or the links weren't as asked within 12 seconds, with what they were instead. A Connect that was too slow isn't canceled, so the node may still bring it up. A Link to whose new link doesn't come up is canceled and keeps the old links. If canceling it failed, the result says so, and that the link may still come up.

app_rpt shows a local monitor link as a normal one, so a Local monitor is sent every time, and reading it back only checks that the link is up. A Command isn't read back. When a node's links can't be read, its Connect, Monitor or Disconnect is sent anyway and the result says it wasn't checked.

A **Play sound** is **Polite** or **Priority**, as you pick in the form under **If someone is talking**:

- **Polite** (the default) waits until nobody is talking on the node, on its own receiver or on a link, and plays once it has been quiet for a moment. If the node stays busy for 5 minutes, it gives up and is recorded as failed. **Run now** on a busy node answers that the sound is waiting, and the last run column shows how it went.
- **Priority** plays at the set time, on top of whoever is talking, and right away with **Run now**. Speech that has to be made for it is made in the minute before, or with Run now first. The list has "(Priority)" after its action. With `holdofftelem = 1` in the node's `rpt.conf`, app_rpt itself may hold it until nobody is talking.

A saved message on a repeater's own radio also [takes turns with the alerts of scheduled links](announce.md#after-a-scheduled-links-alert), a Priority one too. An alert goes first, and a message that can't have its turn within 5 minutes of its time fails with that reason. **Run now** says what it waits for.

This works with no page open. Other actions set for the same time don't wait for a sound. A sound that is removed, edited or paused while it waits doesn't play, which is logged without a **⚠**. An edited one plays at its new time, or with Run now, as any other. Nor does one whose owner may no longer control the node.

A **Play sound** that goes to the node's links is skipped while [an outside node that one of your nodes dialed would hear it](announce.md#when-an-outside-node-would-hear-it), whoever or whatever made that link. A link still connecting doesn't count. The links are read right before it plays, after any wait, and it is skipped too when they can't be read. The last run and the action log name the link. It isn't played later, and the next time on its schedule runs as usual. There is no **⚠**, since nothing has to be put right. **Run now** skips it in the same way; to play it all the same, use [Announce](announce.md), which asks. One that plays on a repeater's own radio plays regardless.

On a repeater that isn't on the dashboard's own Asterisk, a **Play sound** can only be a [saved message](announce.md#on-a-repeater-behind-a-gate) with wording, on the repeater's own radio: its gate speaks the wording. The dashboard's sound files aren't there, and the AMI gate refuses the command that plays one, on its radio or to its links. So the form offers only those messages there, without the links, and says why. A message with [blanks to fill in](announce.md#blanks-to-fill-in) is scheduled in Announce, as for any node. When you save one, the gate is asked whether it can say it. If it can't, you are told why and nothing is saved; if it doesn't answer, the action is saved and you are told that it couldn't be checked.

Any other sound that was set there before, or one to its links, fails each time with the reason and a **⚠**, and can't be resumed. **Edit** opens it and says what is wrong: pick a message with wording and the repeater's own radio, or another node. Or remove it.

**Run now** for a message that a gate speaks answers after a few seconds that it hasn't played yet, if so. It is tried for 5 minutes from when you pressed it, and the last run column shows how it went.

On a site without node roles none of this applies: each action is sent when it comes due, and the result is the node's reply.
