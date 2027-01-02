# 13. Operators may change the Web SDR's band

Date: 2027-01-01. Status: accepted, not built yet. Settled with Cody. Replaces the line in ADR 0012 that the messages that change the band are never sent; the rest of 0012 stands.

## Context

A Web SDR's radio shows one band at a time, the same for everyone on it. The dashboard never changed it, because the Web SDR may belong to someone else and a change disturbs its other users. A site whose Web SDR has one radio and many bands then has to send its operators to the Web SDR's own page to see another. OpenWebRX+ can lock a radio's bands with its magic key, which goes with the message that changes the band.

## Decision

- **Operators and admins may change the band from the dashboard, to one of the bands an admin picked.** With none picked, nobody can, and that is the default.
- **The operator's browser sends the change**, over the connection it already has. It asks the dashboard first, which checks the role and the band and records the request.
- **The key is in the config file**, and the dashboard gives it to that browser in its answer to an allowed request, never in the startup data.
- The message that moves the center frequency to anywhere is still never sent.

## Considered options

- **The dashboard's server sends it.** The key would stay secret, and nobody could go around the list or the record. Rejected: the server would have to reach the Web SDR and take one of its places, against ADR 0012, and it is more code. Operators are trusted with the repeaters already.
- **A second radio on the Web SDR.** It needs no change here, since switching radios moves only the viewer. It adds one band, not any, and a site can still do it.

## Consequences

- An operator can read the key in their browser and use it on the Web SDR's own page, outside the list and the record, until the owner changes it. That holds after their account is removed too. The key also allows whatever else the Web SDR protects with it.
- On a Web SDR that isn't locked, anyone who has its address can change the band on its own page. The dashboard's rule is then only about its own button.
- The record says what was asked for, not what the Web SDR did.
