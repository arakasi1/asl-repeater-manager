# 6. A node sits in one of our hubs; hubs join hub to hub

Date: 2026-12-14. Status: accepted. Issue: #138 (#140 changes Move, #144 adds Link to). Amends ADR 0004's `exclusive` bullet and its Move leaving outside nodes linked.

## Context

The manager verbs came before the direction rule (which end dialed a link) was settled, and three things disagreed with it:

- Move on a repeater replaced its hub links but left an outside node it had dialed.
- `exclusive = no` let a repeater sit in several of our hubs. A repeater in two hubs only links those hubs through itself, on the repeater's own connection, which is the weakest place for the bridge.
- Add on a hub could give it a second outside link, although repeater-lab#57 settled on one outside link per hub.

Scheduled links (ADR 0005) needed one rule for "replace and later restore", and these three cases each answered it differently.

## Decision

- **Replace means every link the node dialed out, never a link dialed into it.**
  - A Move, a Link to and the start of a scheduled link each drop every link the node dialed out and record each one as it was (mode, permanent or not).
  - Undo, and the end of a scheduled link, put each one back.
  - Links someone else dialed into the node are never touched.
- **A repeater or partner hub sits in at most one of our hubs.** `exclusive` is removed, and an old `exclusive = no` is ignored with a warning.
- **Two of our hubs join hub to hub.** A hub dials the other with **Link to**, which replaces whatever it had dialed out. That gives one dialed-out link per hub, whether to an outside node or to another of our hubs, and loops between our hubs are refused.
- **The end of a scheduled link drops first, then restores.** Every other change confirms the new link before it drops the old one (ADR 0002). Here that would put the node in two hubs, or bridge an outside net into ours, for as long as an old link takes to come up, and an old link that never comes up would keep the node on the target. So the node is alone for a moment. Nobody loses control of it: a repeater is commanded over its own AMI login or by the hubs, not over its links. An old link that doesn't come up keeps trying and raises the ⚠.
- **Admins keep one escape hatch:** Advanced controls can still give a hub a second dialed-out link. Nothing tags it. The next replace drops it with the rest, and the restore puts it back.

## Consequences

- Move, Link to and scheduled links all share one rule, so Undo and the end of a scheduled link need no special cases.
- A repeater no longer bridges hubs by accident. A large net that joins two rooms does it hub to hub, which survives a repeater going off the air.
- An admin's extra link can't stay up through a scheduled window. If that ever matters, it needs a per-link "keep" flag.
- A repeater found in two hubs (for example after a link from the Asterisk console) keeps its full card as a warning.

Note, 2026-12-15: the page now has one **Link to** for a repeater, a partner hub and a club hub, where this says Move and Link to. It asks before it replaces a link, on every node. The rules here are unchanged.

Note, 2026-12-17: **Add** on a club hub can join two club hubs too (#207). The hub picked dials the one whose card it is on, as its own Link to would: it replaces what that hub had dialed out, asks first, refuses a loop, can be undone and needs the same permissions. So each hub still has one dialed-out link, and the third case under Context stays closed. The usual direction is for a hub to call into the one it joins, so **Link to** on a hub now keeps our hubs behind **Show our hubs**. Scheduled links are unchanged.
