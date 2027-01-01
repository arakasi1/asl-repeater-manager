# Action log

Operators and admins find it on the [History page](connection-history.md#the-history-page), under **Action log**. Admins see all of it; [what operators see](#what-operators-see) leaves out logins, accounts, the site's settings and addresses. It lists each control action (connect, disconnect, DTMF, commands; on a hub network also link to (entries from before it had that name say move), add to hub, remove from hub, disconnect repeater and undo, with the link commands sent), announcement (and a polite one that gave up waiting, or that an outside node would have heard by then), sound saved, edited, uploaded, or deleted, allow and deny list change, DVSwitch change, favorite added, renamed, moved, or removed, favorites Heading added, scheduled action added, edited, run, paused, or removed, [message scheduled](announce.md#scheduling-a-message) (with "Priority" for a [Priority](features.md#polite-or-priority-for-scheduled-messages) one; pausing, resuming and removing one are logged like any scheduled action's, each run on a repeater has the words it says there, and a deleted message's entry says what it took off the schedule), [scheduled link](scheduled-links.md) added, edited, paused, resumed, removed, or [ended early](scheduled-links.md#ending-one-now), and each of its starts, waits, ends, restored links and spoken alerts (with the words, or why one wasn't played), a [bridge](features.md#a-bridge-leaves-its-hub-while-the-hub-links-out) leaving its hub or going back (`bridge leave`, `bridge return`, by `dashboard`, with the outside node in the detail) or taken out of the hub it was [moved](features.md#a-bridge-moves-between-hubs) from after all (`bridge move finish`, by `dashboard`), a visitor an [open hub](features.md#open-hubs) dropped (`open hub drop`, by `dashboard`, with how many it brought in the detail, or `loop via` the node of ours it made a loop with; one that keeps coming back gets a line every 10 minutes with how many more times it was dropped), config file save or restore, settings backup download or restore, site theme change, reset of everyone's theme, site logo uploaded, replaced, or removed, Asterisk restart, reboot, user added, edited, or removed, password change, login, and login lockout. Each entry has the user, node, target, a short detail, the address it came from, and a result. Passwords and file contents are never stored. A failed login keeps the username as typed, whether or not it matches an account (one that matches none has the detail "unknown username"), which helps when someone can't log in. A password typed into the username box is therefore kept too, so only the first 32 characters are stored (the longest a username can be), and a typed name that matches no account is left out of the user filter list; the search box still finds it.

## Reading it

Each row has when it was, who did it, what it was, the result and a short detail. **What** is in words, with your nodes by name and others by number and callsign, such as "Link Hub → 1950 N0NET". A kind of action the page has no words for shows as it is logged, with its node and target. **Refused** and **Failed** stand out in a frame with a mark; **Done** is gray.

Click a row, or press the arrow at its start, to open it for the rest:

- **Command**: what was sent to Asterisk, a line for each.
- **Detail**: all of it. The row itself shows two lines at most, one on a phone.
- **From**, for admins: the address it came from, or `schedule` for something the schedule did.
- **Logged as**: the action's name in the **Action** filter and the CSV (`link to`), with the node and target numbers.

The log keeps 1000 characters of a detail and ends a longer one with "…". That goes for the words of an announcement or a saved sound too. Entries from 1.1.3 and before were cut at 200 characters, and the rest of those is gone.

A change of links that failed is stored with the reason first and the commands after it, also in the CSV, so when one is too long it is the commands that are cut.

What an entry doesn't have is left out. A row stays open through **Refresh** and **Load older**. On a phone each row is two or three lines, with the same arrow.

## Results

- **done**: the action happened.
- **refused**: the dashboard said no: the user lacks the role, the node is outside their node limit, the input was not valid, or they tried too often. The detail holds the reason shown to them.
- **failed**: the dashboard tried and Asterisk or the server did not do it, for example when Asterisk rejects a command. A wrong password at login is recorded as `login failed` with the result failed.

Refusals are recorded only for logged-in users. Requests from visitors who are not logged in are left out, apart from logins and login lockouts, so nobody can fill the log by poking at the API. Logins themselves are limited to 8 failures per address in 5 minutes (an IPv6 address counts with the rest of its /64); attempts past that are turned away. The first one turned away is recorded as `login locked out`, refused, with the address; the rest of that lockout are not recorded. Once an old failure ages out and the address tries again, a new lockout is recorded the same way.

A scheduled action that is skipped (its owner was removed or lost access to the node, or an outside node would have heard its sound) is recorded as refused, and one Asterisk rejects as failed. On a hub network so is one whose links, read back afterward, aren't as it asked; one that was already in place is recorded as done, with nothing sent.

A change made in **Who can connect** on [several hubs at once](features.md#who-can-connect-on-several-hubs-at-once) has one entry per hub, each with that hub's own result. A hub that was skipped (it would be on its own list, or doesn't have the entry whose comment was changed) is recorded as refused, and one that already had the entry as done.

Denying a linked node with **Disconnect it now** ticked has two entries: the deny, and a `disconnect` with its own result. When Asterisk refuses the disconnect or doesn't answer, that one is recorded as failed and the deny stays done. An entry added or removed is done too when only reading the lists again failed.

## What operators see

Operators see what people and the dashboard did to the nodes: links and other node commands, the manager verbs and undo, the schedule, scheduled links and their alerts, messages, sounds and speech, favorites, allow and deny list changes, DVSwitch (its restart too), and bridges and open hubs acting by themselves.

They never see:

- logins, lockouts, password changes, and users added, edited or removed;
- the site's settings: themes, the logo, how **Disconnect first** starts and the Web SDR's bookmarks;
- config files, Asterisk and server restarts, and settings backups;
- any address. There is no such field in the list and no `from` column in the CSV. An address or a login inside a detail or a target, such as the one Asterisk didn't answer at, reads `(hidden)`;
- that an account was removed or limited. Where that is why something scheduled didn't run, the detail reads "its owner may no longer run it".

The server leaves these out before it searches, filters and counts, so an operator who searches for one finds nothing, and the filter lists don't name it. An operator limited to certain nodes gets only the entries on those nodes, and none without a node, such as a change to the favorites. A kind of action that a later version adds is hidden from operators until it is put on the list of what they may see (`asl_rm/action_kinds.py`).

Viewers and people who aren't logged in don't get the action log, whatever `public` is set to.

## Finding entries

The bar above the table picks a time range (past hour, 3, 12, 24 or 48 hours, 7 days, or everything kept) and narrows by user, action, node, and result; on a phone those are behind **Filters**. What you pick is in the page's address, so you can bookmark or share it. The search box matches every word you type anywhere in an entry as it is logged, for an admin including the address. Search for a node by its number: names and the words under **What** are only how the page shows an entry, so "Connect Hub" finds nothing where "connect 1993" does. An open row's **Logged as** has the words to use. **Load older** pages back through the matching entries.

**Download CSV** saves every entry that matches the current range, filters, and search, newest first, with the time in the server's time zone. Cells that a spreadsheet would read as a formula start with an apostrophe.

Entries are kept for 90 days (`action_days` in `[history]`) in `/var/lib/asl-rm/actions.db`. Settings backups include the log, results and all; restoring a backup made before results existed marks its failed logins as failed and everything else as done.
