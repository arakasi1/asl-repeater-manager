# Coding standards

Read at review time. Mechanical rules are enforced by the hooks in `.githooks/` and `tests/test_registries.py` (see `docs/development.md`), so they aren't repeated here. These are the judgment calls a reviewer checks by reading the diff. Fork-wide rules (opt-in and general, no site names in code) are in `docs/adr/0003-fork-features-are-opt-in-and-general.md`.

## Gate parity

Every route that sends, arms, schedules, enables or replays a command passes the same permission gate as its siblings. When a diff adds or tightens a check on one path, look for the others that reach the same effect: `/api/command`, schedule add, edit, pause/resume and Run now, the run-time check in `Engine._run_job`, the network verbs and Undo. A rule lives in one helper (for example `commands.refuses_advanced`) that every path calls. A check copied inline at each path drifts.

## Private fields per row

Fields that identify a visitor (IP address, ISP) are decided for each row against the requesting user, never once per role: a node-limited operator sees them only on rows for nodes they may control. The same decision covers the JSON, the CSV (header and cells), search filters and anything sent over the websocket. Viewers and logged-out visitors never receive the field at all, not even empty.

## Bounded work on public endpoints

Anything a logged-out visitor can call (`public = read` or `limited`) has a fixed cap on the rows it reads and the work it does per request, across every pass and query it makes, not only the first query. Matching that would be quadratic is indexed instead (by node, then time). Network calls to outside services stay paced (`StatsLimiter`), never per client.

## Upstream edits stay small and labeled

An edit to a file that came from upstream is as small as the feature allows and carries a `Fork feature (...)` or `Fork fix (...)` comment naming the feature, so the next upstream merge shows what is ours. New behavior goes in new modules and files.

## Test the no-roles case

A change to the page or the API includes a test that a site with no `role` keys behaves as before, unless ADR 0003's Exceptions list the change as a general fix.

## Changes without a setting go in ADR 0003's Exceptions

A change gets a dated line in the Exceptions of `docs/adr/0003-fork-features-are-opt-in-and-general.md` when either holds: a site without node roles sees it, or a site with roles gets it without turning on a setting (a new default, a changed layout, a button that moved). A spec saying "no new exception expected" doesn't settle it: check the diff against both cases. A change behind its own setting, off by default, needs no line.

## Commit messages match the final change

Each ticket's commit message describes the change as it finally stands, fixups included. A fixup that adds, drops or reverses behavior leaves the original message wrong (it still names the removed spacing rule, or misses the padding trim a later decision added). Compare the message line by line with the diff and flag anything it claims that the diff no longer does, and any user-visible change it leaves out.

## American spelling

Everything the fork writes is in American English: page text, docs, the glossary, ADRs, comments, docstrings, and function, variable, class and test names (color, labeled, center, neighbor, behavior, license, canceled, gray). A heading that changes spelling changes its anchor, so update the links to it. Exceptions: upstream's own lines, names set by a standard or library (`aria-labelledby`, asyncio's `cancelled()` and `CancelledError`), released changelog entries, closed issues, and any setting, stored browser key, API field or socket message that already ships under another spelling.

The hooks stop a commit whose added lines or message hold a common British form, also inside an identifier (`.githooks/spelling.py`, see `docs/development.md`). The word list is short, so a reviewer still reads for the rest: a word it lacks, or a British name the diff builds on. A name covered by the exceptions above goes in the check's `ALLOWED` list, by its exact spelling, in the commit that first needs it; the asyncio and ARIA names are there already, and so far no name of ours needs it. Only the check itself and its test may hold the British words.
