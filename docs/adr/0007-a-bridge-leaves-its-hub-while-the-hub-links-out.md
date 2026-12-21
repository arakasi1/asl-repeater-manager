# 7. A bridge leaves its hub while the hub links out

Date: 2026-12-18. Status: accepted. Settled with Cody; the radio side is in repeater-lab's research/07 §10. Amended 2026-12-20: a bridge can be moved between hubs (#277).

## Context

A site can carry a digital-mode talkgroup (DMR, through DVSwitch) into one of its hubs, so that the analog repeaters in that hub hear it. That node is a **Bridge**. The first is ZDL's: one DVSwitch stack on the hub server, on a ZDL DMR talkgroup, linked into the ZDL hub.

The rule behind it is that digital never goes through analog to reach digital. Each FM↔AMBE pass costs audio quality and drops the talker's callsign. A hub that links out to an outside AllStar node with its bridge still in it would carry the talkgroup out through a vocoder pass. If that outside node also bridges to DMR, such as UtahDRN's 29630 carrying 314900, the same audio has two paths and loops.

## Decision

- **A bridge dials into its hub,** as repeaters do (a permanent link from the bridge's node). ADR 0006's replace rule never touches a link dialed into a hub. So Link to, Add, scheduled links and Undo on the hub leave the bridge where it is, and joining another of our hubs keeps it.
- **While its hub, or a hub joined to it, has a Linked session (an outside node it dialed), the bridge's link to its hub is dropped.** When the last such link ends, the bridge dials back in. Digital that wants to go somewhere goes there in digital, on its own network.
- **Members' nodes and visitors dialing in don't drop it,** and neither do our own repeaters or hubs joining. Handing the digital side to people listening on AllStar is what the bridge is for.
- **The dashboard enforces it by watching live links,** not only its own actions, so a link made by DTMF, Allmon3 or the Asterisk console counts too. When the dashboard makes the outgoing link itself (Link to, Add, a scheduled link), it drops the bridge first.
- **A bridge's hub is whichever of our hubs it dials, and it can be moved** (#277, decided with Cody on 2026-12-20). Add, from a hub's Link to with the map on, has the bridge's own node dial the new hub, and then the end that dialed the link to the old hub drops it (app_rpt may redial a permanent link the other end dropped), as a repeater moves; Undo puts it back. Any of our hubs can take it, a partner's included. A hub that has a Linked session, or is joined to one that has, can't: the move is refused with the reason, and nothing is sent, so the bridge never lands where it would at once be dropped. The watcher decides that by its own rule, the one above. A move forgets a saved drop for the old hub, so the bridge is never returned there; from then on it leaves and returns with its new hub. Scheduled links don't move bridges.

## Considered options

- **The hub dials the bridge.** Every Link to the hub makes would then drop the bridge as one of its dialed-out links and restore it afterwards. That includes joining another of our hubs, where the bridge should stay. It would need exceptions throughout ADR 0006.
- **A second DVSwitch leg (YSF) into the same hub.** Every DMR↔YSF word would be decoded to analog and re-encoded at the hub. YSF meets DMR on the digital network instead (AmComm's YCS-313 mapping).
- **Leave the bridge in and rely on people to drop it.** People forget, and a forgotten bridge can loop.

## Consequences

- A link made outside the dashboard is seen after it is up, so outside AllStar audio can reach the talkgroup for a second or two before the bridge drops.
- Who dropped the bridge has to be remembered across a restart of the dashboard, so that it is restored only when it was the dashboard that dropped it.
- An admin can still link the bridge by hand; it is dropped again if the hub is linked out.
- Our DVSwitch bridge links only our own analog to our own digital. A bridge made to carry a digital talkgroup into an outside AllStar link would be a later idea, with a rule of its own.
