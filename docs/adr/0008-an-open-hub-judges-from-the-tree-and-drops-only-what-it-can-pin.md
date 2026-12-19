# 8. An open hub judges from the tree, and drops only what it can pin on a link

Date: 2026-12-19. Status: accepted. Settled with Cody (#240).

## Context

An **Open hub** takes any node that dials in, as long as it comes alone. A visitor that brings more nodes **behind** it than the hub's `max_behind`, or that makes a **Loop**, is dropped. To do that, the dashboard has to know which nodes came in through which link.

app_rpt does know: it keeps each neighbor's list per link (`rpt_link.linklist`, from the neighbor's `L` text frames). But it never shows one. Every output merges every link's list into one and sorts it: `xstat`'s `LinkedNodes` (which the dashboard polls), `rpt nodes`, `rpt xnode` and `RPT_LINKS`. No AMI action, event or CLI command gives a single link's list, and no app_rpt change to add one is under way (checked against its source, 2026-12-18).

The "N linked" count on a Linked row is the hub's whole tree less what it reaches by other paths. Outside trees can't be told apart that way, so two outside links that both bring nodes would each be counted with both trees. On an open hub, with several visitors at once or a net linked out, that would drop innocent visitors.

What app_rpt's timing gives instead: a link's list is sent 150 to 250 ms after any link change, then every `linkpost_time` seconds (30 by default). So a newcomer's network lands in the hub's tree straight after its link does.

## Decision

- **The dashboard judges from the hub's tree, offline.** Nodes reached through our own nodes' links (we poll those) are subtracted. What's left belongs to the outside links.
- **Growth is pinned on a link only when it can't be anyone else's:**
  - the link is the only outside link in the hub's group, or
  - it's the newest one, inside its 30-second arrival window, with no other outside link appearing, dropping or changing meanwhile.
- **Nothing that can't be pinned is ever dropped.** The hub tells managers there are nodes behind its visitors it can't place, and accuses no one.
- **A Visitor or Member linked straight to two of our nodes is a loop,** found exactly from our own polls, with no pinning needed.

## Considered options

- **AllStarLink's stats API** (`stats.allstarlink.org/api/stats/<node>`), asked about each Visitor and Member. It's exact, with each node's own links. But it fetches from the internet (opt-in under ADR 0003), shares the 30-a-minute budget with favorites and the map's far rings, can be a minute or more out of date, and is blind to nodes that post no stats. It may come later as an opt-in second source for what the tree can't pin.
- **Capturing the `L` frames off the wire** (IAX2 on UDP 4569). Exact and live, but it needs a capture process running as root: a new privilege, outside what the root helper and its sudoers rule allow.
- **The per-link count by subtraction alone**, as the first draft of #240 had it. Rejected for dropping innocent visitors (see Context).
- **Leave it to the operator's `connpgm` script**, which app_rpt runs on each connect. That's what some hubs do with the stats API, but it sees nothing that changes after the connect, and the dashboard would show nothing.

## Consequences

- A visitor that adds nodes after its arrival window, while another outside link is on the same hub group, isn't dropped. Its growth shows only as the hub's "can't tell whose" line until it is the only outside link left.
- An open hub that is linked out to a net, or joined to a hub that is, can still drop newcomers at arrival. Anything later is marked, not dropped.
- If two outside links both change inside one arrival window, the growth may be pinned on the newer one wrongly. That needs two parties acting within half a minute on one hub, and the cost is one wrong drop of a node that just arrived.
- If app_rpt ever shows each link's own list, this decision should be revisited: it would replace the pinning outright.
