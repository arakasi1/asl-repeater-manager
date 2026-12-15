# 5. Nets are scheduled links, never detected from traffic

Date: 2026-12-14. Status: accepted. Issue: #138 (#145 removes detected nets, #148 adds scheduled links).

## Context

The dashboard called any QSO of at least `net_minutes` (30 by default) a net, and counted nets apart from QSOs. Twelve and a half days of the DARC hub's history showed the rule getting it wrong both ways:

- A net on 2026-12-04 split in two over a 10-minute pause.
- A long ragchew counts as a net.
- A 3½-hour net that Event 1 linked out to on 2026-12-11 counted as one long stretch. All 409 of its key-ups came from outside and none from our RF. The interesting fact, that no local user took part, appeared nowhere.

The gaps between key-ups showed no natural break between 30 s and 15 minutes, so tuning the quiet window or the length can't fix it. At the same time, the scheduler had no idea of a net at all: operators wrote one raw "connect" job for the start and another for the end, which left a partner repeater in two hubs, and then in the club hub all week.

## Decision

- **A net is something people plan, so the dashboard learns about one from the plan, not from the traffic.** A **scheduled link** (glossary) is a named window during which one node is linked somewhere and then put back. Nets are what people use scheduled links for, and "Net" is plain English, not a figure.
- **Detected nets are removed:** the nets count, `net_minutes`, and the "long QSO" idea. A long conversation nobody scheduled is a QSO, and the page shows QSO lengths instead.
- **A scheduled link's figures are what was heard in its window:** key-ups per repeater, how many outside talkers spoke, and unanswered key-ups. They are kept as a summary per run.

## Consequences

- A net that nobody scheduled is never called a net. It shows as a long QSO in the lengths list.
- Net figures answer the question the club asks ("did our users key up during the linked net?"), however long the pauses ran.
- The end of a scheduled link knows about its start (what it dropped and where it should go back to), which two separate jobs never did.
- `net_minutes` in an old config is accepted and ignored with a warning.
