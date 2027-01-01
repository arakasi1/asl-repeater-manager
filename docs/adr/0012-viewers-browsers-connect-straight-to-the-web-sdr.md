# 12. Viewers' browsers connect straight to the Web SDR

Date: 2027-01-01. Status: accepted, not built yet. Settled with Cody (#382, in the map #379; spec #393).

## Context

The dashboard is to show a Web SDR's waterfall and play its audio. The Web SDR may belong to someone else. Each connection to it takes one of its places and always carries the waterfall, about 150 kbit/s, and audio is one frequency per connection. The dashboard's page may connect only to the dashboard itself, by its Content-Security-Policy.

## Decision

- **Each viewer's browser opens its own connection to the Web SDR**, for the waterfall and the audio both. The dashboard's server relays nothing and never connects to it.
- **The page's policy opens for the configured address only**, in `connect-src`, and only for people who may have the Web SDR. A site without one keeps the closed policy.
- **The address is set in the config file**, not on the Admin page, because it opens that policy.

## Considered options

- **Relay both through the dashboard.** One connection could serve every waterfall viewer, the policy would stay closed, and the dashboard could enforce limits. Rejected: the hub would carry all the traffic. All its connections would share one address, so one ban would cut everyone off for 12 hours, and a per-address limit would cap how many frequencies could be heard at once. It is also much more code.

## Consequences

- Every open dock takes a place. So pages let go when nobody is looking, and keep a quarter of the places free.
- The firm limits are the Web SDR's own. The dashboard can only tell its own pages not to connect.
- The Web SDR's owner sees viewers' addresses, and viewers can read its address and everything it sends, its coordinates included. The docs have to say so.
- A dashboard on HTTPS needs a Web SDR on HTTPS.
- A server-side check can't tell whether viewers can connect, so **Check** runs in the admin's browser.
