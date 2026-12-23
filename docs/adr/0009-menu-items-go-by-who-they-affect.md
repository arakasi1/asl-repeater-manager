# 9. Menu items go by who they affect, and Admin and History are pages

Date: 2026-12-22. Status: accepted, and built in #298 to #304, #307 and #308. Settled with Cody (#297).

## Context

Each feature added its menu item where there was room. By fork48, Settings mixed this browser's choices with a site-wide setting and a set of controls, the user's menu mixed a password with running the site, and every node's menu opened the same site-wide schedule. The two logs were in different places. Everything opened as a popup, with no address, and the logs' tables scrolled sideways in them.

## Decision

- **Where an item goes depends on who it affects.** What changes only this browser is in **Settings**, for everyone. What changes or inspects the site is in **Admin**, for admins only. What happened is in **History**.
- **Admin and History are full pages with addresses.** Settings stays a popup, so the page shows a theme as it is tried.
- **Advanced controls stay a popup over the live page**, opened from the user's menu, though only admins have them: whoever sends a raw command needs to see the map react.
- **Actions and sessions stay two lists**, side by side in History. Most sessions are people dialing in, with no action behind them.
- **Operators see the action log through a list of what they may see**, never a list of what they may not. A new kind of action is hidden from them until someone adds it.

## Considered options

- **One large Admin popup.** It keeps the live page in view, but has no address, and up to nine tabs and wide tables don't fit one.
- **One combined log.** Its columns would hardly overlap, and people dialing in would bury what the operators did.
- **Only on sites with node roles**, as ADR 0003 would have it. Rejected: none of this is about hubs, and it would mean keeping two sets of menus.

## Consequences

- Admins leave the live page while they are in Admin or History.
- Operators lose the System popup. They keep the header's load and disk figures.
- A new feature's setting has one place to go, and a new kind of action has to be sorted before the tests pass.
