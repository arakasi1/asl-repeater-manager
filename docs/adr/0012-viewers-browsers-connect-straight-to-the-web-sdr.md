# 12. Viewers' browsers connect straight to the Web SDR

Date: 2027-01-01. Status: accepted, and built in #394 to #406. Settled with Cody (#382, in the map #379; spec #393). [ADR 0013](0013-operators-may-change-the-web-sdrs-band.md) lets operators change the band, which this one ruled out.

## Context

The dashboard shows a Web SDR's waterfall and plays its audio. The Web SDR may belong to someone else. Each connection to it takes one of its places and always carries the waterfall, about 150 kbit/s, and audio is one frequency per connection. The dashboard's page may connect only to the dashboard itself, by its Content-Security-Policy.

## Decision

- **Each viewer's browser opens its own connection to the Web SDR**, for the waterfall and the audio both. The dashboard's server relays nothing and never connects to it.
- **The page's policy opens for the configured address only**, in `connect-src`, and only for people who may have the Web SDR. A site without one keeps the closed policy.
- **The address is set in the config file**, not on the Admin page, because it opens that policy.

## Considered options

- **Relay both through the dashboard.** One connection could serve every waterfall viewer, the policy would stay closed, and the dashboard could enforce limits. Rejected: the hub would carry all the traffic. All its connections would share one address, so one ban would cut everyone off for 12 hours, and a per-address limit would cap how many frequencies could be heard at once. It is also much more code.

## Consequences

- Every open dock takes a place. So pages that only watch let go when nobody is looking, keep a quarter of the places free, and all leave for a moment each hour, so that a radio can return to its scheduled band.
- The firm limits are the Web SDR's own. The dashboard can only tell its own pages not to connect, and each of them goes by itself: it can't know of others at the same address, and several that connect at once can get that address banned.
- The messages that change the band for everyone are never sent. That too is only the page's doing, since the connection doesn't pass the dashboard.
- The Web SDR's owner sees viewers' addresses, and viewers can read its address and everything it sends, its coordinates included. [The docs](../web-sdr.md#what-viewers-and-the-owner-see) say so.
- A dashboard on HTTPS needs a Web SDR on HTTPS.
- A server-side check can't tell whether viewers can connect, so **Check** runs in the admin's browser, and so does the copy of the Web SDR's own bookmarks.
