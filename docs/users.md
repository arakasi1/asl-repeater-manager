# Users and accounts

The first visit asks for the admin account (see [Install](install.md) for the setup code). After that there are three roles:

- **Viewers** watch the node cards and last heard. Find a node and Favorites (on a site with node roles, in the header's [Find & favorites](features.md#find--favorites-drawer) drawer) are for operators and admins, so viewers and visitors who are not signed in do not see them.
- **Operators** also control nodes, optionally limited to certain node numbers, and get Announce, Schedule (on a site with [node roles](features.md#node-roles-labels-and-hub-membership), [Scheduled links](scheduled-links.md) and [scheduled messages](announce.md#scheduling-a-message) instead), Who can connect and DVSwitch (only its status on a bridge [kept for admins](dvswitch.md#tuning-for-admins-only)). With node roles they can also write, upload, edit and delete [saved messages](announce.md#saved-messages) (a limit to certain nodes covers playing them; the messages are shared by the whole site, so a change also reaches schedules on other nodes) and [add and remove nodes and callsigns on a hub's allow list](features.md#advanced-controls-and-announce-on-hub-menus), or [of several hubs at once](features.md#who-can-connect-on-several-hubs-at-once); DVSwitch is in the admins' Advanced controls there.
- **Admins** also manage users, and get the [Admin page](admin.md) and the [admin tools](admin.md#admin-tools).

The control bar shows only for operators and admins, and lists only the nodes their account may control. Connect, Monitor and Local monitor ask before they link a node, from the buttons, Enter in Target, and a double-click or a row's button in Find a node and Favorites alike; DTMF and the `commands.ini` commands don't ask ([A question before every link](features.md#a-question-before-every-link-general-fix)). On a site with [node roles](features.md#advanced-controls-and-announce-on-hub-menus), operators use the manager verbs instead, and only admins get the control bar, in a popup opened from **Advanced controls…** in their menu, under their name; Disconnect all, DTMF, Monitor, Local monitor and `commands.ini` commands are refused to operators there. The Find & favorites drawer is for watching there: double-click, Connect and Monitor no longer link from it, only an admin's click puts a node in Target, a linked favorite names the hub or repeater it's linked to, and **Show on** limits a favorite added in the Favorites header to one of the nodes the account may control (Edit list's **Show on** column changes it later), while Find a node's **+ Favorite** always adds it for every node ([Favorites on sites with roles](features.md#favorites-on-sites-with-roles)). Someone who isn't logged in can watch when `public = read` or `public = limited` in `[server]`; with `public = none` they see nothing until they log in. See [Who sees what](#who-sees-what).

A login lasts 12 hours. When it runs out, an open page says "Your login has expired. Log in again.", shows the logged-out view and opens the login dialog; nothing you tried is sent again by itself. A dialog with unsaved typing in it stays open until you close it, and a tab of the [Admin page](admin.md) with unsaved edits stays until you leave it, so you can copy your work first ([Expired logins](features.md#expired-logins-general-fix)).

An open page's live data ends with its login, on every site: within 10 seconds of a login running out, a logout in another tab, a changed password or the user's removal, the server closes the page's live connection. The page then does the same as when a login runs out, and goes on as someone who isn't logged in, or shows the login screen with `public = none`. Changing a user's role or nodes doesn't close it.

The username can be typed in capitals or lower case when logging in, so a callsign works either way; the password must match exactly. The account keeps the name it was added with, and a new one can't differ from another only in capitals ([Usernames in any case](features.md#usernames-in-any-case-general-fix)).

Anyone logged in can change their own password with **Account** in the header. It asks for the current password, and logs out every other browser signed in as that user.

## Managing accounts

Admins manage the accounts in the [Admin page](admin.md)'s **Users** tab, the first one. Its table has each account's name, role, nodes and last login, with **Edit** and **Remove**.

- **Add user** and **Edit** each open a small form. Edit changes the role and the nodes, and can set a new password (leave it blank to keep the current one); a new password asks first and logs that user out everywhere.
- **Nodes they may control** is **All nodes**, or **Only these nodes** with at least one ticked. A node in someone's limit that isn't on the site any more says so and stays in the limit until you untick it.
- **A limit on an admin** guards against mistakes, not against someone who means to get around it. The dashboard refuses an admin the nodes outside their limit, but they still manage every account, their own included, so they can lift the limit or give another account more nodes than they have. With the [admin tools](admin.md#admin-tools) on they can also edit the config files and restore backups. For a limit that holds, make the account an operator.
- **Last login** comes from the successful logins in the [action log](action-log.md), so an account with none there says how far back that goes, "none in 90 days". A login lasts 12 hours and counts once, when it was made. The first admin account is logged in as it is created, which isn't in the log as a login.
- **Remove** asks first; that user's scheduled actions stop running. The last admin cannot be removed or turned into an operator or viewer.

## Who sees what

`[server] public` decides only what someone who isn't logged in gets. Roles decide what logged-in people get, and they are the same under every `public` value.

- **`read`** (the default) lets anyone watch everything a viewer sees. It suits a LAN or a VPN.
- **`limited`** lets anyone watch the live network and its activity, but the server leaves out what is about running the site and its records (connection history, favorites). It is meant for a dashboard open to the internet. Someone who isn't logged in may hold 10 live connections per client address (an IPv6 client per /64); the next is refused (HTTP 429) until one closes.
- **`none`** shows the login screen until you log in.

An unknown value falls back to `read`.

| | Not logged in: `none` | `read` | `limited` | Viewer | Operator account | Admin |
|---|---|---|---|---|---|---|
| Node cards, links, keyed state, network strip | ✗ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Last heard, today's counters, [Stats](stats.md) page | ✗ | ✓ | ✓ | ✓ | ✓ | ✓ |
| [Connection history](connection-history.md) and its CSV | ✗ | ✓ (no IPs) | ✗ | ✓ (no IPs) | ✓ (with IPs) | ✓ (with IPs) |
| Favorites files and their activity | ✗ | ✓ | ✗ | ✓ | ✓ | ✓ |
| Host-health pill (load, temperature, disk, uptime) | ✗ | ✓ | ✗ | ✓ | ✓ | ✓ |
| [Repeater health dots](features.md#health-dot-on-repeater-tiles) (each repeater's own figures) | ✗ | ✓ | ✗ | ✓ | ✓ | ✓ |
| Operator tags on a partner's nodes, and their [colors](features.md#color-with-meaning-on-tags-and-rows) | ✗ | ✓ | ✓ | ✓ | ✓ | ✓ |
| [Site tag](features.md#site-tag) on your own nodes | ✗ | ✓ | ✓ | ✓ | ✓ | ✓ |
| [Repeater frequencies and tones](features.md#repeater-frequency-and-tone) | ✗ | ✓ | ✓ | ✓ | ✓ | ✓ |
| [Tones from AllStarLink's directory](configuration.md#tones-from-allstarlinks-directory) (when turned on) | ✗ | ✓ | ✓ | ✓ | ✓ | ✓ |
| [Callsign names](configuration.md#callsign-names) (when turned on) | ✗ | ✓ | ✗ | ✓ | ✓ | ✓ |
| [Network map](features.md#network-map), when it's on | ✗ | ✓ | ✓ | ✓ | ✓ | ✓ |
| [Network map's **Pop out** button and map-only page](features.md#network-map-the-map-only-page-and-pop-out) (`/?view=map`), as the map | ✗ | ✓ | ✓ | ✓ | ✓ | ✓ |
| [Network map's far rings](features.md#network-map-far-rings), with `asl`: their **+N** counts, and opening and closing branches (for everyone looking) | ✗ | ✓ | ✓ | ✓ | ✓ | ✓ |
| The [Web SDR](web-sdr.md), when one is set: its address, name and [bookmarks](web-sdr.md#bookmarks) | ✗ | ✓ (✗ with `access = login`) | ✓ (✗ with `access = login`) | ✓ | ✓ | ✓ |
| What is wrong with the Web SDR's setup, **Check**, its list of bookmarks to edit, and the copy of its own | ✗ | ✗ | ✗ | ✗ | ✗ | ✓ |
| Each hub's [next scheduled link](scheduled-links.md#what-is-next-on-the-hub-card): its name and start time | ✗ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Each hub box's [schedule line](scheduled-links.md#on-now-and-up-next-in-the-hub-box) and its week's agenda, with the map on: the names, start and end times, whether each is one-time, and whether one is on now | ✗ | ✓ | ✓ | ✓ | ✓ | ✓ |
| The name of the [scheduled link](scheduled-links.md) that made a link, and [when it ends](scheduled-links.md#when-it-ends-on-the-hub-card) | ✗ | ✗ | ✗ | ✓ | ✓ | ✓ |
| Root-helper flag, setup state and setup-code path | ✓ (for the first-run setup) | ✓ | ✗ | ✓ | ✓ | ✓ |
| Command templates (`commands.ini`) | ✗ | ✗ | ✗ | ✗ | ✓ | ✓ |
| Control bar, manager verbs, Find a node, Favorites panel and its [Edit list](features.md#edit-list-in-favorites-general-change), [Scheduled links](scheduled-links.md), Announce | ✗ | ✗ | ✗ | ✗ | ✓ | ✓ |
| Announce: save, upload and delete sounds; edit [saved messages](announce.md#saved-messages) (with node roles) | ✗ | ✗ | ✗ | ✗ | ✗ (✓ with node roles) | ✓ |
| Announce: [schedule a message](announce.md#scheduling-a-message), and Coming up (with node roles) | ✗ | ✗ | ✗ | ✗ | ✓ (on the hubs and repeaters they may control) | ✓ |
| [Schedule](schedule.md) | ✗ | ✗ | ✗ | ✗ | ✓ (admins only with node roles) | ✓ |
| Who can connect: change a hub's allow list | ✗ | ✗ | ✗ | ✗ | ✓ (with node roles, but not its first or last entry, nor removing the site's own nodes) | ✓ |
| Who can connect: change [several hubs at once](features.md#who-can-connect-on-several-hubs-at-once) (with node roles) | ✗ | ✗ | ✗ | ✗ | ✓ (allow lists of the hubs they may control, by the same rules on each) | ✓ (both lists) |
| Who can connect: change the deny list | ✗ | ✗ | ✗ | ✗ | ✗ | ✓ |
| Users, [Admin page](admin.md) (server status, AllStar database), admin tools, backups | ✗ | ✗ | ✗ | ✗ | ✗ | ✓ |
| [Action log](action-log.md) | ✗ | ✗ | ✗ | ✗ | ✓ ([without](action-log.md#what-operators-see) logins, accounts, site settings, config files, restarts, backups and addresses; only on their nodes if they are limited to some) | ✓ |

With `limited`, everything is left out by the server itself, not just hidden by the page: anything sent to someone who isn't logged in counts as published. The page hides the health pill and repeater health dots and **History** when the server leaves them out. With `limited`, connection history and favorites answer "login required" to someone who isn't logged in, and the live connection sends them no favorites activity and no callsign names. IP addresses and ISPs never go to anyone below an operator account, whatever the setting.

Since `limited` leaves out the setup state, a new site with `limited` doesn't offer the first-run setup on its page. Create the admin account first (see [Install](install.md)), then switch to `limited`.
