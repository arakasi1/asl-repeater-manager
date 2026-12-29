# 7. A bridge leaves its hub while the hub links out

Date: 2026-12-18. Status: accepted. Settled with Cody; the radio side is in repeater-lab's research/07 §10. Amended 2026-12-20: a bridge can be moved between hubs (#277). Amended 2026-12-27: a person can keep a bridge in for one outside link, and a scheduled link can move a bridge. Amended 2026-12-28: the dashboard finishes a move of its own that was cut short (#344).

## Context

A site can carry a digital-mode talkgroup (DMR, through DVSwitch) into one of its hubs, so that the analog repeaters in that hub hear it. That node is a **Bridge**. The first is ZDL's: one DVSwitch stack on the hub server, on a ZDL DMR talkgroup, linked into the ZDL hub.

The rule behind it is that digital never goes through analog to reach digital. Each FM↔AMBE pass costs audio quality and drops the talker's callsign. A hub that links out to an outside AllStar node with its bridge still in it would carry the talkgroup out through a vocoder pass. If that outside node also bridges to DMR, such as UtahDRN's 29630 carrying 314900, the same audio has two paths and loops.

## Decision

- **A bridge dials into its hub,** as repeaters do (a permanent link from the bridge's node). ADR 0006's replace rule never touches a link dialed into a hub. So Link to, Add, scheduled links and Undo on the hub leave the bridge where it is, and joining another of our hubs keeps it.
- **While its hub, or a hub joined to it, has a Linked session (an outside node it dialed), the bridge's link to its hub is dropped.** When the last such link ends, the bridge dials back in. Digital that wants to go somewhere goes there in digital, on its own network.
- **Members' nodes and visitors dialing in don't drop it,** and neither do our own repeaters or hubs joining. Handing the digital side to people listening on AllStar is what the bridge is for.
- **The dashboard enforces it by watching live links,** not only its own actions, so a link made by DTMF, Allmon3 or the Asterisk console counts too. When the dashboard makes the outgoing link itself (Link to, Add, a scheduled link), it drops the bridge first.
- **A bridge's hub is whichever of our hubs it dials, and it can be moved** (#277, decided with Cody on 2026-12-20). Add, from a hub's Link to with the map on, has the bridge's own node dial the new hub, and then the end that dialed the link to the old hub drops it (app_rpt may redial a permanent link the other end dropped), as a repeater moves; Undo puts it back. Any of our hubs can take it, a partner's included. A hub that has a Linked session, or is joined to one that has, can't: the move is refused with the reason, and nothing is sent, so the bridge never lands where it would at once be dropped. The watcher decides that by its own rule, the one above. A move forgets a saved drop for the old hub, so the bridge is never returned there; from then on it leaves and returns with its new hub. Scheduled links don't move bridges.

## Amendment, 2026-12-27: a bridge can be kept in, by choice

Settled with Cody. The rule above stays the default: with nobody choosing otherwise, a bridge leaves while its hub links out. What changes is that a person may decide otherwise for one outside link, knowing that the digital side will be heard there. Where this section and the Decision disagree, this section holds.

- **The choice belongs to one outside link,** and ends with it. It survives a restart of the dashboard and a short drop and reconnect of that link. A bridge stays only while every outside link that reaches it was chosen for, so a link made by DTMF, Allmon3, the console, Advanced controls or a scheduled raw command still takes it out: nobody was asked.
- **It is asked where the link is made.** The question for a hub's Link to has a box, off by default, when that link would take a bridge out: one to an outside node, or one that joins the bridge's hub to a hub that links out. A hub's scheduled link has the same box, and scheduled links from before it keep the default. While its run is in progress, its box also covers a bridge that comes into a hub its link reaches, by the bridge's own scheduled link or going home from one, for the outside links the run brought there and no other.
- **Moving into a hub that links out warns and asks, in place of the refusal** above. That is also how a bridge that has already left is brought back while the link is up. A hub that isn't answering is still a reason to refuse.
- **A bridge has a Link to and a Disconnect of its own.** Its Link to offers our hubs only, never an outside node.
- **A scheduled link can move a bridge into one of our hubs,** and puts it back at the end, unless someone moved it by hand meanwhile. If the target links out at the start and the bridge wasn't set to be kept in, it stays where it is and moves when that link ends, if the window is still open. Set to be kept in, it stays for the whole window, whatever outside link reaches it there, since that was chosen for the window. A bridge that has left the target for an outside link is still on its scheduled link, not moved by hand. It has no alerts: speech on the talkgroup would be heard far beyond our repeaters.
- **Operators may choose it,** if they may control the bridge and the hubs. The action log says who did, and the bridge's card says that it is kept in and for which link, to everyone who sees why a bridge is out.

Not chosen:

- **A switch on the bridge** that keeps it in until turned off. A forgotten one would take away the protection for every later link.
- **A list of outside nodes where a bridge may never be kept in,** because they carry the same talkgroup. The warning is enough until one loops.

## Amendment, 2026-12-28: the dashboard finishes its own move, and only that

Settled with Cody (#344). A move links the new hub before it drops the old link, so a drop that fails, or a stop of the dashboard in between, leaves the bridge in two hubs. Each move is therefore saved before the dial, and while a saved move is unfinished the new hub wins: once its link is up, the watcher has the end that dialed the old link drop it, again and again while it shows.

- **A second link without a saved move stays.** Someone made it by hand, with DTMF or at the console, and that is how the two are told apart. A saved move ends as soon as what can be read shows that either of its links is gone, when its dial fails, with the next move of that bridge, its Undo included, and with a Disconnect or Remove that dropped one of its links, so a link made by hand later is never taken for part of it. A hub that dialed the bridge and doesn't answer may be redialing it unseen, so that link isn't gone until the hub says so.
- **The old link of an unfinished move doesn't come back.** Whatever is done with the bridge before the move is finished drops that link too, but the Undo of that, or the end of its scheduled link, brings the bridge back to one hub, the one that the move was to. A second link without a saved move is put back with the other.
- **The rule for a hub that links out comes first.** When the new hub links out by then and nobody chose to keep the bridge in, the bridge leaves that one and stays in the old hub. The move is finished only while the bridge's link to the new hub is up and nothing takes it out of there, so it never ends in no hub.
- **Nothing counts on a link that was told to go.** It can still show for a moment, or the answer to its drop be lost. An Undo, a move, a Remove or a scheduled link's end that would leave the bridge there waits until it is gone, was refused, or still shows 30 seconds later. Gone, the bridge is linked there anew where it is to be there, and a Remove from the only hub it is left in is refused once.
- **A canceled dial that comes up after all is the link to go** (#350, added the same day). When the new link doesn't come up in time and the command that takes it back is refused or gets no answer, the bridge wasn't moved: it stays in the old hub, or goes back there from outside. So that failed dial doesn't end the matter. It is saved, and the watcher drops the late link while the bridge is in another hub, is to go back to one, or was disconnected since. When it is all that the bridge has, it stays. The late link has 30 seconds from the cancel to show, and once it was seen and is gone, or is dialed anew, the matter is over. A link made by hand to the same hub before that can't be told from the late one, and is dropped.
- **What an Undo told to go is saved with its drop** (#351, added the same day), so a restart while that link still shows doesn't take it for one made by hand and leave the bridge out.
- **So is what a round takes out itself** (#353, 2026-12-29), when the hub links out or before Disconnect first: a restart while that link still shows doesn't take the bridge for back in its hub. While the dashboard runs, it knows its own drop anyway. A link that is still there after 30 seconds counts as there, and the drop is forgotten. One that was seen gone before the restart isn't waited for: a link there by then is a new one.
- **Remove means "stay out", as Disconnect does** (#355, decided with Cody on 2026-12-29). A bridge can still be in the hub its saved drop is for: that drop was refused, had no effect or hasn't shown yet. Taken out of there by a person or a scheduled Remove from hub, it isn't brought back when the outside link ends. The saved drop is forgotten before anything is sent; one for another hub is kept. A Remove that was refused or never sent puts it back as it was. With its answer lost the drop stays forgotten, as the bridge may have left; if it hasn't, it is a bridge in a hub that links out like any other.
- **Undo of a Remove or a Disconnect puts the wait back too** (#355). When the change forgot a saved drop and the hub links out as it is undone, to whichever outside node, the drop is saved again and nothing is dialed to that hub, so the bridge goes back when nothing keeps it out any more. With the hub free the bridge is linked again. When there was no saved drop, an Undo into a hub that has linked out since is still refused: the bridge wasn't waiting for anything. So is the Undo of a Remove when the bridge has another link by then, as it would stay there and not go back.

Not chosen: taking the bridge out of any second hub, whoever linked it there.

## Considered options

- **The hub dials the bridge.** Every Link to the hub makes would then drop the bridge as one of its dialed-out links and restore it afterwards. That includes joining another of our hubs, where the bridge should stay. It would need exceptions throughout ADR 0006.
- **A second DVSwitch leg (YSF) into the same hub.** Every DMR↔YSF word would be decoded to analog and re-encoded at the hub. YSF meets DMR on the digital network instead (AmComm's YCS-313 mapping).
- **Leave the bridge in and rely on people to drop it.** People forget, and a forgotten bridge can loop.

## Consequences

- A link made outside the dashboard is seen after it is up, so outside AllStar audio can reach the talkgroup for a second or two before the bridge drops.
- Who dropped the bridge has to be remembered across a restart of the dashboard, so that it is restored only when it was the dashboard that dropped it.
- An admin can still link the bridge by hand, outside the page's Link to; it is dropped again if the hub is linked out.
- A bridge kept in sends its talkgroup out through a vocoder pass, without callsigns, and loops if the outside node carries the same talkgroup. The dashboard can't tell; it only warns.
- Our DVSwitch bridge links only our own analog to our own digital. A bridge made to carry a digital talkgroup into an outside AllStar link would be a later idea, with a rule of its own.
