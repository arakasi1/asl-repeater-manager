# Scheduled links

On a site with [node roles](features.md#node-roles-labels-and-hub-membership), a scheduled link takes a node somewhere for a set time and then puts it back: a weekly net, for example. Open **Scheduled links…** from a hub card's **More** menu (with the network map on, its [hub box](features.md#network-map-the-hub-box)'s **⋯**), or from the **⋯** of a repeater's tile or a [bridge's](#a-bridge-into-one-of-your-hubs) card. The dialog opens with that node picked.

Each one has a name, a node, where to link it, a start and an end, and the days it repeats on or a single date. It can link:

- one of your hubs to an outside node, or to another of your hubs;
- a repeater or a partner hub into one of your hubs, or to an outside node. A repeater with `control = hub` can only go into a hub, as with Link to;
- a [bridge](#a-bridge-into-one-of-your-hubs) into one of your hubs, never to an outside node.

## What happens

- **At the start** the node is linked as [Link to](features.md#manager-verbs-link-to-add-remove-disconnect-undo) does it. The new link comes up first, then every link the node had dialed out is dropped. Links dialed into it stay. If the new link is refused or doesn't come up, the node stays where it was. When a link that didn't come up couldn't be canceled either, the result and the **⚠** say that it may still come up: check the node's links then. An old link that can't be dropped bridges two hubs, so that is tried again every 10 seconds for as long as the node is on its target, and the node gets a **⚠**.
- **At the end** it [waits for a pause](#the-end-waits-for-a-pause), so it doesn't cut a conversation short. The scheduled link is dropped, and then the old links are made again as they were: transceive or monitor, permanent or not. The node is alone for a moment in between, so it is never in two hubs at once. A node that had no link before has none again. A repeater with `control = direct` dials its old hub itself, also when it was the hub that had dialed it, so a gate in front of that repeater must allow the hub as a link target.
- **A hub with a [bridge](features.md#a-bridge-leaves-its-hub-while-the-hub-links-out)** that is linked to an outside node, or joined to a hub that is, has the bridge dropped before the start dials, and the bridge dials back in after the end, even one that is [kept in](features.md#a-bridge-kept-in-by-choice) for another link. Tick [the box to keep it in](#keeping-a-bridge-in) and it stays. The drop and the return are sent to the bridge's own node: the scheduled link never takes the bridge for one of the hub's links to replace or put back.
- **Already there at the start?** Nothing is sent, and the end leaves that link alone. If the node is linked to its target in some other way (as a monitor, or while it is in another hub too), nothing is sent either, and after 2 minutes the start is skipped with a message that says how.
- **Moved by hand during the window?** It stays where it was put. That also goes for a move made while the dashboard was stopped, and for one made while the end is being tried again, even back onto the target. An old link that someone links again during the window stays too. Until the end time **Scheduled links…** still lists the run, and says that the node was moved by hand. That is for Link to, Advanced controls, DTMF and the console: ✕, Unlink and Disconnect [ask what you want](#dropping-its-link-by-hand).
- **A link that drops for a moment** is still there. A node has left its target only when its link has been missing for a few seconds, at both ends where both are yours, and isn't being redialed.
- **An old link that doesn't come up** doesn't keep the node on the target. It is made anyway, and a permanent one keeps trying.
- **A node that can't be read for a moment** costs no start: as long as nothing came of it, a start is tried again every 10 seconds for 2 minutes. After that it is skipped with a **⚠**. A start that is refused isn't tried again.
- An end that is refused, or whose node isn't answering, is tried again every 10 seconds for up to 12 hours. An old link that a node takes but doesn't even keep dialing is made again for about 5 minutes. Then the node gets a **⚠**, and someone has to link it by hand.
- **The next scheduled link on the node** doesn't wait for such an end. Once the node has left the earlier target, the next one starts on time, and the links that were still to be made come back at its end, unless someone has moved the node since: then it goes back to where they put it. If the earlier target is a hub that isn't answering, it may still have the node. Its link is dropped as soon as it answers, also when the later ones are over by then, for up to 12 hours. After that the node gets a **⚠**. A link to it that somebody makes on the dashboard meanwhile stays. While the node can't be taken off the earlier target, the next one waits, and is skipped after 2 minutes.
- **A hub that isn't answering** costs no start. A repeater or partner hub that shows no hub it is in may be in that one, so a start waits for it, for 90 seconds at most, and not at all if it was read in the last 10 minutes and didn't have the node. Then the node is linked, and the [action log](action-log.md) says what couldn't be told. If the node turns out to be in that hub when it answers, that link is dropped like any other old one, and comes back at the end. One that somebody made on the dashboard meanwhile stays. If the scheduled link's owner may not control that hub, the node goes back there at once instead, with a **⚠**. At the end only the target and the old hub have to answer, and a hub that had the node when it was last read, not more than 10 minutes ago: someone may have put it there. A hub that was silent all along and then turns out to have the node as well, once that is back in another hub, has its link dropped.
- **One that can't be read**, after a damaged restore for example, is paused with a **⚠**, and the others go on. Edit it or remove it.
- An old link is not made again if it would now close a loop between your hubs, if its partner hub has joined another hub since, or if someone has linked the node elsewhere as well.

While a scheduled link is up, people who are logged in see its name:

- **To an outside node:** in place of **Linked** on the hub's row, and on the tile of a repeater that is out on it ("On Sunday Net (1986 N0SWN)"). Anyone else sees **Linked**.
- **Between two of your own nodes** (a repeater or partner hub in a hub, or two hubs): on the line below the hub card's row, in front of [when it ends](#when-it-ends-on-the-hub-card). The row keeps its own tag. Two hubs each have it on their card, whichever of them was linked. The tile of a repeater that it put into a hub says so too: "In Event 1 · Sunday Net".

Anyone else sees only the tag and the hub. A link that someone made by hand, or that was there before the start, has no name, with one exception: when someone takes the node off its target by hand and links it there again before the end time, the scheduled link goes on with that link. It has the name and the end, and is dropped at the end like the first one.

A net made of several links is several scheduled links. Give them the same name, days and times, and the dialog lists them under one heading. Each keeps its own **Edit**, **Pause** and **Remove**.

## Keeping a bridge in

On a site with a [bridge](features.md#a-bridge-leaves-its-hub-while-the-hub-links-out), the form has a box for a hub's scheduled link (a bridge's own has [another](#keeping-it-in-for-the-whole-window)): "Keep DMR Bridge in. It will be heard on 1986." It is not ticked, and the bridge then leaves its hub while the hub is linked out, as always. It is off for every scheduled link made before the box was there.

- **Ticked,** each run keeps in every bridge that its link would have taken out: one in the hub that is linked, or in a hub joined to it. That is the choice Link to offers ([a bridge kept in](features.md#a-bridge-kept-in-by-choice)), saved before the hub dials, so the bridge isn't dropped even for a moment. Its card says "Kept in while Hub is linked to 1986".
- **A bridge that is out at the start** of a hub the link reaches is chosen for too, and comes back in once no other link keeps it out. So is one that is out because the hub was on the target already: the hub is sent nothing then, and the bridge comes in. One that someone disconnected stays out.
- **A bridge that comes in during the window** is kept in for that link too: by [its own scheduled link](#a-bridge-into-one-of-your-hubs), or going home at the end of one. So a bridge that visits Event 1 while Hub is on a net goes home to Hub on time and stays, and one due in Hub as the net starts joins on time, whichever starts first. Any other outside link there still keeps it out until that one ends. A bridge someone moves in by hand is asked about as always, and one that someone took out isn't brought back.
- **Linked to another of your hubs,** it is for the outside nodes that hub, or one joined to it, is linked to at the start. A link one of them makes later in the window takes the bridge out, as does any other outside link nobody chose it for.
- **It ends with the link:** at the end of the window, or before when the link is gone for 30 seconds. An old link to an outside node that the end puts back takes the bridge out. When the hub was on the target already, the end leaves that link, and the bridge stays in until it ends.
- **The list** says "Keeps DMR Bridge in" on each one that has it. A change is for the next start: a run in progress goes on as it started.
- **Who may:** someone who may control every bridge of the site. Others don't get the box, except to turn it off, and may not resume one that has it. The owner's right is looked at again at each start, for each bridge, the hub it is in and the hub that is linked out: without it the hub is linked all the same and the bridge leaves. It is looked at in the same way when a bridge comes in later: without it that bridge waits, as with no box. The action log says which bridge was kept in for which outside node, in the start's entry or in that of the bridge's own start or return, and why one wasn't at the start ("DMR Bridge not kept in: bo may not control 1988").

## A bridge into one of your hubs

A [bridge](features.md#bridges-in-their-hub) can have scheduled links of its own, into one of your hubs, partner hubs included: the talkgroup joins the club hub for the Sunday net and goes back afterward. The form offers only your hubs for it. It moves as its own [Link to…](features.md#a-bridges-own-menu) moves it, and everything above holds, with these differences:

- **A hub that links out makes the start wait,** unless [the box](#keeping-it-in-for-the-whole-window) is ticked, or that hub's own scheduled link [keeps the bridge in](#keeping-a-bridge-in) for that outside link. A bridge is only in a hub that is linked to an outside node, or joined to a hub that is, when someone chose that ([why](adr/0007-a-bridge-leaves-its-hub-while-the-hub-links-out.md)), and at the start nobody is there to be asked. So the bridge stays where it is, and moves within 10 seconds of that link's end, for as long as the window is open. The dialog says since when it waits and for what: "Waiting since Sun Dec 20, 19:45 MST: Event 1 is linked out to 1983, so DMR Bridge can't join it until that link ends". If the window closes first, the run is skipped, with that reason and a **⚠** on the bridge's card. A waiting start doesn't hurry the end of another scheduled link on that hub.
- **Moved into that hub by hand while its start waits,** the bridge stays there at the end: a person decided where it is, so the scheduled link sends nothing.
- **Editing it while its start waits** keeps the start waiting as long as the edit leaves it in place: the same bridge, hub, day and start time, and an end still to come. It then goes by what you saved, so ticking the box has the bridge join at once. An edit that takes that start away ends the wait, and the action log says "its waiting start was dropped". **Pause** ends it too.
- **A target that links out during the window** takes the bridge out, as always, unless that box is ticked, and the bridge comes back when that link ends. It is still on its scheduled link meanwhile. If the end comes while it is out, it goes home right away.
- **Home** is the hub it was in at the start. If it was out of its hub just then, because that hub linked out, home is the hub it was to go back to. If home links out at the end, the bridge waits and goes back when that link ends, as its card says, unless home's own scheduled link [keeps it in](#keeping-a-bridge-in) there. The bridge's own node dials home, also when it was the hub that had dialed it.
- **A hub that isn't answering** can hold up its start as it does its Link to: any of your hubs may have the bridge without its showing, unless the bridge dialed it. After 2 minutes the start is skipped, unless it was waiting for an outside link already. At the end its home has to answer, since it may be linked out.
- **After Asterisk restarts** during the window, the bridge is on the link its node makes at startup. It is left there, as any node is.
- **Nothing is said on the air:** a bridge's scheduled link has no alerts, since they would go out on the talkgroup.

### Keeping it in for the whole window

The form of a bridge's scheduled link has a box of its own, not ticked: "Join Event 1 even if it is linked to an outside node, and stay until the end. DMR Bridge will be heard there."

- **Ticked,** the bridge joins on time, also when the hub is linked to an outside node or joined to a hub that is, and stays until the end, for whatever outside link reaches that hub meanwhile: one the dashboard makes, a scheduled one, or one made by DTMF, Allmon3 or the Asterisk console. A net dialed five minutes after the start doesn't take it out.
- **The talkgroup is heard on all of those outside nodes,** without the talkers' callsigns, and loops if one of them carries the same talkgroup. The dashboard can't tell. **Disconnect** on the bridge, or **✕** on its row, takes it out at once, and it stays out.
- **It is for that hub and that window only.** At the end, after the wait for a pause, the bridge goes home, where the usual rule holds: if home is linked out, it goes back when that link ends. If someone moves the bridge to another hub during the window, an outside link takes it out there as always.
- **Already in that hub at the start,** nothing is sent, and it is kept in there until the end. If it was out of that hub, because the hub links out, it comes back in for the window. The end leaves it in the hub, and it leaves again if the hub is still linked out.
- **On the page:** its card says "Kept in while Event 1 is linked to 1983" while such a link is up. The list says "Keeps DMR Bridge in for the whole window", and the action log has it in the start's entry, with the outside nodes there were by then.
- **Who may:** whoever may schedule the bridge into that hub. At the start the owner must also be allowed to control a hub joined to it that is linked out, as for Link to, or the start is skipped with a **⚠**.
- A change is for the next start: a run in progress goes on as it started, also after a restart of the dashboard.

## The end waits for a pause

From its end time, a scheduled link stays up until the net is over. It ends as soon as one of these is true:

1. **A pause:** nobody has keyed up for 3 minutes, on either side of the link. If it has been that quiet already, it ends at the end time. A net that runs late is heard to its end, and one whose net control drops out for a minute or two goes on.
2. **Something else is about to start:** 1 minute before the next scheduled link, or a scheduled action that changes links, on the same hub or node, so that it finds the links put back. Only ones that are on count. Plays and commands don't. Two links that each join two of your hubs count as related too, since together they could make a loop.
3. **The limit:** 3 hours after the end time, whoever is talking. It is for an outside node that never goes quiet.

Which key-ups count depends on what is linked:

| Linked | Key-ups that hold it |
| --- | --- |
| A repeater to one of your hubs | everything heard on that hub |
| A repeater to an outside node | everything the repeater hears |
| A bridge to one of your hubs | everything heard on that hub |
| One of your hubs to an outside node | everything heard on your hub |
| A partner hub to one of your hubs, or one of your hubs to a partner hub | everything heard on either hub |
| One of your hubs to another | everything heard on either hub |

- Kerchunks don't count. While someone is keyed it can't be told yet whether it is a kerchunk, so the end waits until they let go; if it was one, the pause goes on as if it hadn't happened.
- **One ends as another starts:** when the next scheduled link or action on the node or hub starts at the end time itself, there is no time to wait. The end goes at once, and then the other one starts.
- **After a restart** the 3 hours still run from the end time. The 3 minutes of quiet start again, since nobody was listening. A node that stopped answering is not taken for a quiet one either.
- A node that was already on its target, or was moved by hand, has nothing to drop, so it doesn't wait.
- The key-ups are heard with no page open. With Last heard turned off, the dashboard polls the hubs and repeaters for this only from shortly before an end until it is done.

The times are settings, in minutes, in `asl-rm.ini`:

```ini
[scheduled_links]
; How long nobody may have keyed up before the end goes ahead.
end_pause_minutes = 3
; How long after the end time it goes whoever is talking.
end_limit_minutes = 180
```

They can be fractions, such as `1.5`. A value that isn't a number above 0 is ignored with a warning in the log. `end_local_minutes` is ignored with a warning too, and can be taken out of the file: up to version 1.2.0, only local key-ups held a link after that many minutes.

## Ending one now

A running scheduled link has an **End now** button on its entry at the top of the **Scheduled links…** dialog, for a net that is over early, or one whose other side won't stop talking. It asks first: "End Sunday Net now? Canyon Point goes back to where it was."

- **It is the end above, at once** instead of after the end time and a pause, and it also cuts short a wait for a pause. The scheduled link is dropped and the old links are made again. The [alerts](#what-it-says-on-the-air) set for its end play, so a repeater's warning still comes before the drop, and that can take 30 seconds and the warning's length.
- **Only that one ends,** for this window. A net made of several scheduled links has a button on each. The window doesn't start again, also after an edit or a restart, and the next one starts as planned.
- **From the hub's agenda:** the On now row of [the hub's week](#on-now-and-up-next-in-the-hub-box) has **End now** too. It ends every scheduled link of that name on that hub with one question, which names each node that goes back: "End Sunday Net now? Ridge Hill and Mesa Peak go back to where they were." Only someone who may end them all has it there. If the net changes while you read, it asks again.
- **You needn't wait for it:** the entry says "ending now" until it is done, and how it went is in the list, as after every end. One that fails is [tried again, with a **⚠**](#what-happens), and one cut short by a restart carries on.
- **No button** while it is still starting or ending already, while the node is off its target, and when the node was on its target before the start, since there is nothing to put back. In a net of several, the agenda's button leaves such a node out, and the hub then says On now for it until the end time. The agenda has no button while any of the net is still starting. If the node has just left, or the scheduled link has ended meanwhile, the page says so and nothing is sent.
- **A bridge's** goes home, or waits to while home links out, as at [its usual end](#a-bridge-into-one-of-your-hubs).
- There is no Undo. [Link to](features.md#manager-verbs-link-to-add-remove-disconnect-undo) links the node there again, as an ordinary link.

### Changing when one ends

**Change end…**, beside **End now** on the entry, is for a net that runs late, or one that will be over early. It opens a small form that names the scheduled link and its present end, with **+15 min**, **+30 min** and **+60 min**, a time to type, and **Cancel**. There is no second question.

- **The buttons** count from the end time, or from now once that has passed, so +30 always gives at least 30 more minutes.
- **A time** can be sooner or later than the end time. It is on the dashboard's clock, and means the next time that clock shows it: 00:30 typed at 22:00 is half an hour past midnight.
- **Only this window changes.** The scheduled link keeps its times, so next week's is as planned. You can change the end as often as you like, and a restart keeps it. A net made of several scheduled links has a button on each.
- **From the hub's agenda:** the On now row of [the hub's week](#on-now-and-up-next-in-the-hub-box) has **Change end…** too. It moves every scheduled link of that name on that hub to one new end, so that no node goes back alone. The buttons count from the latest end among them. If one of them can't take the new time, none of them changes, and the page says which node it is about and why: "Mesa Peak: Late Net starts at 21:31, so this can run until 21:30 at the latest". If the net or its end changed while the form was open, nothing is changed either: the form says so and shows the end as it is now.
- **The new end [waits for a pause](#the-end-waits-for-a-pause) like any other,** and the 3 hours count from it. One that was waiting already is simply linked again until then. The alerts for its end play at the new one. Nothing is said on the air about the change.
- **What is refused:** a time that has passed, one more than 12 hours ahead, and one that leaves less than 1 minute before something that this one has to make way for: another scheduled link or action on the same node or hub, or its own next window. The page then names what starts, and the latest time that works: "Late Net starts at 21:31, so this can run until 21:30 at the latest". What starts before the present end is in the way only of an end at that moment or less than 1 minute before it. A later one still works, and the page says so: "Joins Later starts at 20:56, so this can end by 20:55, or from 20:57 on". If you made it end sooner, it can go back to the end its window had, or later, past what starts in between. The exception is another scheduled link of the same node that someone saved meanwhile.
- **No button** where [End now](#ending-one-now) has none, and for the same people. A node that End now in the agenda leaves out keeps its end here too.
- The hub card's countdown and [On now](#on-now-and-up-next-in-the-hub-box) follow on every open page. The [action log](action-log.md) has who changed it, from when to when (`change scheduled link end`), with an entry for each scheduled link that changed.

### Dropping its link by hand

When you drop the link that a running scheduled link made, with the **✕**, a hub's [**Unlink from …**](features.md#unlink-in-a-hubs-menu) or **Disconnect** on a repeater or bridge, the question says so: "Remove Canyon Point from Event 1? Sunday Net has Canyon Point on Event 1 until Sun Jan 17, 21:00 MST. Ending it also puts Canyon Point back where it was." It has three answers:

- **End Sunday Net** is [End now](#ending-one-now) for that one: the old links come back.
- **Only unlink** drops what you asked and nothing else. That scheduled link is over for this window: nothing is put back, nothing happens at its end time, there is no **⚠**, and it doesn't start again before its next window. **Undo** makes the link again as an ordinary one, without the name or an end. A bridge can't be put back that way while its hub links out: Undo then says so, and the bridge stays out.
- **Cancel** leaves everything as it is.

**Disconnect** on a bridge asks this too while it is out of its hub for an outside link, since it would no longer go back there. If a scheduled link started or ended while you were reading, you are asked again. A link that was there before the start, or whose scheduled link is ending already, has the usual question. When the drop is refused, or the link is still there 12 seconds later, the scheduled link goes on and ends on time.

## When it ends, on the hub card

While a scheduled link is up, the line below its row on the hub card says when it ends. On a row between two of your own nodes the name is in front: "Sunday Net · until 21:05 MST".

| Line | When |
| --- | --- |
| "until 21:05 MST" | until 15 minutes before its end time |
| "ends in 4:32" | the last 15 minutes, counting down |
| "waiting for a pause · by 00:05 at the latest" | past its end time, while it [waits for a pause](#the-end-waits-for-a-pause) |
| "ending now" | the pause has come, the end is forced, or someone used [End now](#ending-one-now), and the link is being dropped. The line goes with the row |

- **The end time** is the new one once someone [changed it](#changing-when-one-ends).
- **The latest time** is the limit after the end time, or 1 minute before something else that is scheduled on the same hub or node, if that comes first. It changes when someone adds, edits, pauses or removes that other one.
- **Hover over the line** for the rule, with your own settings: "Ends after 3 minutes with nobody keyed up; at 00:05 MST whatever is on the air." Once it is ending, it says that instead.
- **Times** are on the dashboard's clock, whatever zone the browser is in. The countdown allows for a browser whose clock is off. Open pages follow each change by themselves, within 10 seconds. The countdown can stand at 0:00 for that long.
- **Who sees it:** everyone who is logged in, whatever their role, as with the name. People who aren't logged in are sent none of it, under any `public` value.
- **Where:** on the hub card's row for the link, whether it goes to an outside node or to another of your own. A link between two hubs, a partner's included, has it on both cards. A repeater's tile has the name but not the end, and the network map has neither. A repeater's link to an outside node is on no hub's card, so its end shows only in the **Scheduled links…** dialog.

## What it says on the air

A scheduled link tells the people on its node what is about to happen. Nothing has to be set up: each alert has a standard message made from the scheduled link's name, its two nodes and its start.

| Linked | Before the start | At the end, once the pause has come | After it has left |
| --- | --- | --- | --- |
| A repeater to one of your hubs | on the repeater's own RF | on the repeater's own RF | on the repeater's own RF, once its old links are made again |
| A repeater to an outside node | the same | the same | the same |
| One of your hubs to an outside node | on the hub, to its links | nothing: the outside node would hear it | on the hub, to its links, before its old links are made again |
| One of your hubs to another, or to a partner hub | on the hub that is linked, to its links | nothing | the same |
| A partner hub to one of your hubs, or to an outside node | on the partner hub, to its links | nothing | the same |

A [bridge](#a-bridge-into-one-of-your-hubs) has none.

They always play on the node that is linked, the one picked under **Node**, never on its target. On a repeater linked to Event 1 they say:

- "Sunday Evening Net starts at 7:45 PM. This repeater will be linked to Event 1."
- "Sunday Evening Net is ending here. This repeater is leaving Event 1 now."
- "Sunday Evening Net has ended here. This repeater is no longer linked to Event 1."

On a hub they name it by its label instead of "This repeater", since they go to everything linked to it. Where the node they play on has a `callsign` set in `nodes.ini`, they end with it: "This is N0CALL." It is left out if it makes the message longer than `max_chars` in `[sounds]`. They say a label as it is in `nodes.ini`, without the [suffix](features.md#repeaters-with-the-same-name) the page adds when two nodes share one. A node with no label is read digit by digit.

**On the air** in the dialog shows the words. For each alert you can keep the standard message, write [your own words](#your-own-words), pick a saved sound of up to 60 seconds (not a message with [blanks to fill in](announce.md#blanks-to-fill-in), as nobody is there to ask), or turn it off. For a repeater behind a gate, the sounds are [the gate's own](#repeaters-behind-a-gate). The standard message follows later changes to the name, time, labels or callsign. The warning before the start can play at any time from 2 minutes before it, so your own words should name the time rather than say "in 2 minutes". Typed speech uses the first installed voice. QST and callsigns go to the voice letter by letter, also in names and labels; the dialog and the action log show them as written. A saved message says the node's own [club name and callsign](announce.md#opener-closer-and-callsign).

A hub with no radio needs `linktolink = yes` in `rpt.conf`, or nobody hears it: see [Announce](announce.md).

### Your own words

**My own words** starts with the words of the standard message, to change as you like. Until you change them, they follow the name, nodes and start in the form. After that they stay as you typed them, so check them when you change the scheduled link.

To have a part follow later changes by itself, write one of these in its place. It is filled in each time the alert plays:

| Blank | What it says |
| --- | --- |
| `{name}` | the scheduled link's name |
| `{start}` | its start, such as "7:45 PM", "noon" or "midnight" |
| `{node}` | the node that is linked: its label, or "This repeater" on a repeater |
| `{target}` | where it is linked to: its label, or its number digit by digit |
| `{club}`, `{callsign}` | the `club` and `callsign` of the node the alert plays on, set in [its own section of `nodes.ini`](announce.md#opener-closer-and-callsign) |

- **The preview** below the box shows the finished words for the node and link in the form, when there is a blank in them. It names a club name or callsign the node doesn't have set.
- **At the end,** `{start}` is the start of the window that is ending, even if the scheduled link was edited meanwhile. In a run that began before an upgrade to the version with these blanks, it says "the start time".
- **No other blank works,** since nobody is there to ask, and a brace that isn't part of a blank is refused too. Own words saved by an older version with braces in them were read out as typed, and now aren't played until you correct them: their alert fails with that reason and a **⚠**, and the link runs all the same.
- **The length limit** counts the finished words, as in [Announce](announce.md). A [gate's](#repeaters-behind-a-gate) counts them with the letters spelled out, which is longer, so saving can refuse words that look short enough. The same goes for a name or label that makes them too long later: the alert isn't played then.

### Outside nodes never hear them

What a hub plays goes to everything linked to it, through your other hubs too. So right before each one the dashboard reads the links again, from the hub on through every one of your nodes they lead to. The alert is skipped when:

- the hub, or any of those nodes, has dialed an outside node, also if that link is still connecting, or the start is about to drop it;
- it can't tell who dialed a link to an outside node;
- one of those nodes isn't answering, so its links aren't known.

People who dialed in to your hubs are your own users, and do hear it. While an alert plays, which takes a few seconds, Link to on the nodes that hear it is refused with "a change to … is still running". An outside node linked at that moment with Advanced controls or by a command can still hear the rest of it.

### On time, or not at all

- The warning before the start waits until nobody is talking on the node. If it can't be over before the start, it isn't played. The start never waits for it.
- At the end, the drop waits for a repeater's warning: at most 30 seconds until it is ready and nobody is talking, and then its length. On a hub, the old links wait in the same way for the confirmation, since they may lead to an outside node again. A repeater's confirmation waits for up to a minute, and holds up nothing.
- When something else starts on the same hub or node, the alerts at the end are over half a minute before that, or aren't played. At the [limit](#the-end-waits-for-a-pause) they play as at any other end, so a repeater's warning has half a minute to find a gap, and is left out when nobody stops talking.
- On a repeater, an alert goes before a [scheduled message](announce.md#after-a-scheduled-links-alert) that is due at the same time. It waits for one that is already playing, or for another alert there, as it does for people talking, and no longer than that.
- Right before it plays, it is checked again that the scheduled link is still on and unchanged, that its owner may still control the node, and that the node is still where the alert says.
- None is played twice, also not after a restart.

The lead time is a setting, in minutes:

```ini
[scheduled_links]
; How long before a start its warning plays.
alert_lead_minutes = 2
```

### When one isn't played

The link is made or dropped all the same, and the [action log](action-log.md) has a `scheduled link alert` with the reason. Each one that did play is there too, with its words.

- **Skipped:** nothing has to be put right, so there is no **⚠**. The node stayed busy, an outside node would have heard it, the owner may no longer control the node, speech isn't installed on the dashboard's machine (see [Announce](announce.md)), the node can't play anything, or its gate wouldn't take the words or stopped answering. If the gate stopped answering just as it was told to play the alert, the log says that it isn't known whether it played. It isn't sent again, so nobody hears it twice.
- **Failed:** someone has to put something right, so the node gets a [**⚠**](features.md#failure-flag-for-scheduled-actions). Your own words have a blank that can't be filled in, such as a callsign that is no longer set, or have become too long. The saved sound is gone or has become too long, making the speech failed, or Asterisk or the gate refused to play it.

**Which nodes can play:**

- those of the Asterisk on the dashboard's own machine, since it plays files from there: the node's `host` in `nodes.ini` has to be `127.0.0.1` or another address or name of that machine;
- a repeater elsewhere with [a gate that can play](#repeaters-behind-a-gate).

Any other node has its alerts skipped. The dialog says so, and why, when you pick it.

### Repeaters behind a gate

A repeater with its own Asterisk elsewhere can play its alerts when its AMI login goes through [`allstar-ami-gate`](https://github.com/arakasi1/asl-repeater-manager/blob/main/gate/README.md), with `[speak]` or `[play]` turned on there and `mode = write` for the dashboard's login. Nothing is set on the dashboard: it asks the gate what that login may use.

- **On its own RF only.** The gate can't play to links, so a hub elsewhere has its alerts skipped.
- **Speech** is made on the repeater, with the voice set there, about a minute before it is due. The gate has its own limit for a text, 300 characters unless it is set otherwise, and takes letters, digits and common punctuation only. It is sent the words with QST and callsigns spelled out, so "N0CALL" counts as 16 characters there. Saving your own words says so if they are too long or have something else in them, such as `_` or `*`. A standard message is shortened to fit: first it loses the callsign at its end, then its second sentence. The dialog shows what is left.
- **Saved sounds** are the files in the gate's sounds folder, put there by hand. The dialog lists those in place of the dashboard's own. The gate doesn't say how long one is, so the dashboard allows 20 seconds for it. A longer one plays to its end, also while the links change.
- **A change on the gate**, such as an upgrade or a section turned on, is noticed within 10 minutes; a new sound within half a minute.
- **A gate that doesn't answer** when an alert is made ready is asked again, twice at most, as long as the alert can still be on time.
- While the gate can't be asked, the dialog lists no sounds, but an edit keeps the ones that were set.
- The gate keeps at most 5 texts per node that weren't spoken yet, and 20 within 10 minutes. Over that, an alert is skipped with the gate's reason.

## What is next, on the hub card

On a site with the map off, each hub card shows the next scheduled link on that hub: "Next: Sunday Evening Net, Sun Dec 20, 19:45 MST". It counts the ones where the hub dials out and the ones that bring a node into it, so a link between two of your hubs is on both cards. A repeater's link to an outside node is on no hub's card. Paused ones don't count. If two start at the same time, the first by name shows.

**Visitors see it too.** Everyone who may watch the network gets the name and the start time, including people who aren't logged in with `public = read` or `limited`. So choose a name you would publish; the dialog says so under **Name**. The server sends them nothing else: not the nodes, the owner, the end, or whether a run worked. With the map on, the [schedule line](#on-now-and-up-next-in-the-hub-box) also tells them the end, and whether one is on now. With `public = none`, nobody gets it until they log in.

The line says what starts next, not what is on now; [when that ends](#when-it-ends-on-the-hub-card) is on its row, for people who are logged in. From the minute one starts, it shows the one after it, which may be the same one next week. It changes by itself on open pages: at once when someone adds, edits, pauses, resumes or removes one, and within 10 seconds of a start.

With the network map on, the hub box has a [schedule line](#on-now-and-up-next-in-the-hub-box) in place of this line.

## On now and up next, in the hub box

With the [network map](features.md#network-map) on, each [hub box](features.md#network-map-the-hub-box), on its map (a hub with nothing linked too) and on **List**, has a schedule line under its name in place of the card's "Next:" line:

- **On now:** "● On now · Sunday Evening Net · until 21:00", in the linked color, while a scheduled link involving the hub is under way. It follows the run, not the clock: while the end [waits for a pause](#the-end-waits-for-a-pause) it says "until a pause", then "ending now" while the end goes ahead, and it goes once the end is done. A run whose node was already on the target at the start counts too. A start that failed doesn't.
- **Moved off the target?** On now goes while the node is off its target, whoever or whatever took it off, and Up next takes its place. It comes back when someone links the node there again before the end time, since the scheduled link then goes on with that link. Either takes about 15 seconds. It stays through a redial or a short dropout, while the hub or node can't be read, and while [a bridge](#a-bridge-into-one-of-your-hubs) is out for an outside link and is to come back. Of several links of one event, one whose node is there is enough.
- **Up next:** "Up next · Sun 19:45 · Sunday Evening Net · in 4 h" otherwise: the next start on the hub within the next 7 days, with how soon it is ("in 25 min", "in 4 h", "in 3 d") on the dashboard's clock. Past its start time it says "starting" until the node is on the target and On now takes over (a hub that doesn't answer can hold a start for up to 2 minutes, and an outside link [a bridge's](#a-bridge-into-one-of-your-hubs) until its window closes); a start that fails or is missed gives way to the next. A start further off isn't shown, and a hub with nothing in the week has no line.
- **Which hubs:** as the "Next:" line: the hub a node is brought into and the hub that dials out, so a link between two hubs, a partner's included, is on both boxes. A repeater's link to an outside node is on no hub's box. Several links of one event (the same name, several repeaters into one hub) are told once. Paused ones don't count; a run already under way goes on regardless.
- **Three rows** that keep the box's size: "Up next · in 4 h" or "● On now", the name, cut short where the box is narrow, then the start ("Sun 19:45") or the end ("until 21:00"). Hover it for the whole line.
- **The week:** click or tap the line, or press Enter on it, for the hub's agenda: what is on now first, then every start on the hub in the next 7 days (up to 50), under Today, Tomorrow and the date ("Wed Dec 23"), each with its start, end and name. A one-time link is marked **One time**; the rest repeat weekly. A link on several days of the week is on each of them, an event of several links once, and paused ones not at all. With nothing more in the week it says "Nothing scheduled this week". It opens under the line, or as a sheet from the bottom of the screen on a phone, and closes with ✕, Escape or a click outside, which puts you back on the line. It stays up to date while it is open. For operators who may end what is on now, that row has [End now](#ending-one-now) and [Change end…](#changing-when-one-ends).
- **Times** are on the dashboard's clock, as the dialog's, written "19:45" like the rest of the page.
- **Visitors see it too:** everyone who may watch the network, including people who aren't logged in with `public = read` or `limited`, gets the name, the start and end times, whether it is a one-time link, and whether it is on now and waiting for a pause, for each start in the week. Choose a name you would publish. The server sends nothing else: not the nodes beyond the hub, the owner, or how its runs went. With `public = none`, nobody gets it until they log in.
- It changes by itself on open pages: at once when someone adds, edits, pauses, resumes or removes one, as a run starts, starts to wait and ends, within 10 seconds of a start passing, soon after a node leaves its target or is back on it, and as the day turns, so Today and Tomorrow move on.
- **Turn it on:** it comes with the map (`network_map = local` or `asl`) on a site with node roles. A site with the map off keeps the "Next:" line, and the map-only page and **Pop out** have no schedule line.

### On a repeater's card

A repeater's card, wherever the map's main view shows it (on the map and on **List**), has a line of its own under its name for the scheduled link that moves it, beside the line in the box of the hub it goes into:

- **Up next:** "Up next · into Hub · Sun 19:45": the hub it goes into and its next start within the next 7 days. As on the hub's line, past its start time it stays up next until the repeater is on the hub; a start that fails or is missed gives way to the next.
- **On now:** "● On now · in Hub · until 21:15" while its run is under way, with "until a pause" and "ending now" as on the hub's line. It goes while the repeater is off the hub, by the same rule.
- **The week:** click or tap the line for the [agenda](#on-now-and-up-next-in-the-hub-box) of the hub it goes into. Hover it for the link's name.
- A long hub name wraps onto a second line rather than being cut short. A link to an outside node (only where the repeater dials its own links) says the link's name in place of the hub, and opens no agenda.
- A partner's hub has a hub box, so its links are on the box's line, as before.
- **Visitors see it too,** as the hub's line: the name, the start and end times, whether it is on now and waiting for a pause, and the hub of ours it goes into. An outside node is never named.

## Times

- Times use the clock and time zone of the machine the dashboard runs on, shown at the top of the dialog. Each scheduled link shows its next run, and the hub cards use the same clock.
- The dashboard looks every 10 seconds, so a start can be up to 10 seconds late, and an end up to 10 seconds after its pause has come.
- An end earlier than the start is on the next day. The days are the days it starts: Sunday 23:00 to 01:00 ends on Monday.
- When the clocks change, starts and ends follow the [schedule](schedule.md)'s rules. A window that lies wholly inside the skipped hour doesn't run that day.
- If the dashboard isn't running at the start, the start is skipped, unless it is back within 2 minutes. A bridge's start that [waits for an outside link](#a-bridge-into-one-of-your-hubs) goes on waiting. If it stops during the window, it carries on when it is back, and does the end even if that time has passed, after [a pause](#the-end-waits-for-a-pause).
- A one-time link turns itself off as it starts. Edit it to give it a new date.

## What is refused

Saving or resuming one is refused, with a message that names the other, when:

- it overlaps another scheduled link of the same node. One that starts as another ends is fine, and so are several nodes joining one hub at the same time. A partner hub sits in one hub at a time, so linking one of your hubs to it counts as its own link too;
- it would link a [bridge](#a-bridge-into-one-of-your-hubs) to anything but one of your hubs, or give it an alert;
- it would make a loop between your hubs together with others at the same time;
- it would start while an earlier run on the same node is still going.

Paused ones don't count until they are resumed.

## Pausing, editing and removing

These leave a run in progress alone. It ends as it would have, by its own end time, and the node is put back. To end it at another time, use [End now](#ending-one-now) or [Change end…](#changing-when-one-ends), or save [another end time](#another-end-time-while-it-is-running) and say that it is for this one too.

- **Pause** keeps it without running it. Windows that pass while it is paused are not reported as missed.
- **Edit** changes it from the next start, and turns it on again. A bridge's start that [waits for an outside link](#a-bridge-into-one-of-your-hubs) goes on waiting, unless the edit takes it away. A run in progress keeps the alerts it started with, and [keeps the bridge in](#keeping-a-bridge-in) or not as it started.
- **Remove** asks first.

### Another end time while it is running

When you save an edit with another end time while that scheduled link is running, the page asks about the running one: "Sunday Net is running now. End this one at 20:30 too?"

- **This one too** saves the edit and changes when the running one ends, as [Change end…](#changing-when-one-ends) would: to the next time the dashboard's clock shows it, by the same rules. The action log has both, as `edit scheduled link` and `change scheduled link end`.
- **Only future ones** saves the edit alone. The running one ends when it was to.
- **Cancel** saves nothing and leaves the form as you filled it in. So does changing something in the form before you answer.

If the running one can't end then, or it has ended or begun to end meanwhile, **This one too** saves nothing and the page says why: "Late Net starts at 21:31, so this can run until 21:30 at the latest. Nothing was saved". You can still pick **Only future ones**. Its own next window counts as the edit has it, so one that you move to before the new end is in the way too.

Only the end can apply to the running one. New days, another start, node or target, and changes to the alerts or to keeping the bridge in are for the next start, whichever you pick. There is no question when the end time stays the same, when the scheduled link isn't running, or where [Change end…](#changing-when-one-ends) isn't offered to you.

## What was heard during each run

Every finished run keeps a summary. Everyone who is logged in finds them under **Scheduled links** on the [Stats page](stats.md#scheduled-links), so this Sunday reads beside last Sunday. Each holds:

- when the link was up, and the planned times if they differ, with the end that someone [changed it to](#changing-when-one-ends) as the planned one;
- the start of the first key-up and the end of the last;
- key-ups, kerchunks and RX time on each repeater;
- how many different outside nodes talked;
- how many key-ups went [unanswered](last-heard.md#unanswered-key-ups).

The [activity timeline](stats.md#the-activity-timeline) on the same page draws each run as a band named after it, on the hub it linked (both hubs, when it joined two of yours), from when the link was up to when it was dropped, so you can see whether the net filled its window.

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
- A node someone moved by hand is counted until its link was last seen, and one that someone [only unlinked](#dropping-its-link-by-hand) until then.
- An end that was given up after 12 hours is counted until then, or until the link was last seen.

The figures come from [Last heard](last-heard.md), so they need it on. They include what was heard with no page open and before a restart, but not while the dashboard was stopped. Once counted they are kept for good, like the daily totals, whatever Last heard or the scheduled link itself goes through. No callsign, outside node number or address of anyone who talked is kept with them.

## Who may

- Operators and admins, for what they could do themselves with Link to: the account must be allowed on the node, and on the target if it is one of yours. Saving, editing and resuming all check this.
- It runs with the permissions its owner has when it starts. The owner is whoever added or last edited it. If they have lost access, or may not control a hub the node would leave, the start is skipped. Resuming checks the owner too, and doesn't change who it is.
- [End now](#ending-one-now), [Change end…](#changing-when-one-ends) and [dropping its link by hand](#dropping-its-link-by-hand) take the same access to the node and the target, whoever the owner is; from the hub's agenda, to those of every scheduled link it would end or change. The hubs the node goes back to aren't checked, as at every end.
- The end always runs, so a node isn't stranded when its owner loses access during the window. It is not announced then: an alert is a play, and takes its owner's right to play on the node.
- Operators see the scheduled links of the nodes they may control, at either end. Admins see all of them.

## When something goes wrong

Every start, wait, end and restored link is in the [action log](action-log.md) as `scheduled link start`, `scheduled link start wait` (a bridge's, for an outside link), `scheduled link wait`, `scheduled link end` or `scheduled link restore`, with the commands sent and the reason for any failure. A wait says what it waits for, once as it begins. The first `scheduled link end` says why it went then: the pause it found, what forced it, or that it was ended early by hand. Who did that is in an entry of its own, `end scheduled link`, and so is who changed an end, `change scheduled link end`. A start that failed or was skipped, an end that has to be tried again, and an old link that didn't come back put a [**⚠**](features.md#failure-flag-for-scheduled-actions) on the node's hub card, repeater tile or bridge's card. Clicking it opens this dialog.

Scheduled links are kept in `scheduled_links.db`. They are in the accounts part of a [settings backup](backup.md). Restoring one never brings back a run that was in progress when it was made, and leaves a run in progress now alone. The summaries of past runs are with the daily totals in `totals.db`, in the history part, so either part can be restored without the other.
