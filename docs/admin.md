# Admin

## The Admin page

Admins pick **Admin** in their menu, under their name in the header. It is a full page with a list of tabs on the left (a dropdown on a phone), and **← Dashboard** goes back, to the nodes you had chosen there.

### Users

The accounts, with each one's role, nodes and last login, and where you add, edit and remove them. See [Managing accounts](users.md#managing-accounts).

### Schedule

Every [scheduled action](schedule.md) on the nodes you may control, with a filter by node. [Scheduled links](scheduled-links.md) are in each node's menu instead.

### Site

What you set here changes the site for everyone; what changes only your own browser is in **Settings**.

- **Default theme**, with **Reset everyone to the site default**: see [The site default](themes.md#the-site-default).
- **Site themes**: custom themes everyone can pick. See [Site themes](themes.md#site-themes).
- **Site logo**: shown beside the site's name. See [Site logo](themes.md#site-logo).
- **Disconnect first**: how the control bar's **Disconnect first** box starts each time someone loads the dashboard. With the box on, linking a node drops the local node's other links first. Whoever uses the bar can change the box until they load the page again. On a site with [node roles](features.md#advanced-controls-and-announce-on-hub-menus) only admins have that box, in Advanced controls.

Each change is saved as you make it, and is in the [action log](action-log.md).

### Web SDR

There when `asl-rm.ini` names a [Web SDR](web-sdr.md): the address in use, and every problem found in its setup when the dashboard started. It is set in the file, not here. **Check** [tries the address from your browser](web-sdr.md#check-it-from-your-browser) and says what is wrong if it doesn't work. **Bookmarks** are [other frequencies to name in the dock](web-sdr.md#bookmarks): add, edit and delete them here, or [copy the Web SDR's own](web-sdr.md#copy-the-web-sdrs-own-bookmarks) by ticking them. They work with a bad address too.

### Status

The computer the dashboard runs on: OS, CPU, memory, disks, temperature, addresses, AllStar packages, Asterisk's version, and the services named in `[system] services`. Operators and viewers keep the [figures in the header](node-status.md).

### AllStar database

What a node's Asterisk database holds, such as its allow and deny lists. Read-only, with a filter.

### Addresses, Refresh and logins

- **Each tab has its own address**, such as `/?view=admin&tab=status`, so Back, reload, bookmarks and a middle click work. An address with a tab it doesn't know opens the first one.
- **Refresh** at a tab's top right loads it again, beside when that was last done. Nothing on the page refreshes by itself. A tab with a half-filled form asks before you leave or refresh it.
- **Logged out**, an address asks for the login and then opens the tab you asked for. An operator or viewer is told it is for admins only, and the server refuses them what the tabs show.
- **It doesn't watch your nodes:** the page has no live view, so an open one doesn't count as someone watching, and key-up alerts come only from an open dashboard.

## Admin tools

Where `[admin] enabled = yes`, the Admin page has a **Maintenance** group with four more tabs:

- **Restart:** reload or restart Asterisk, restart app_rpt, and reboot or power off the server.
- **Config files:** edit `rpt.conf`, `iax.conf`, `extensions.conf`, and ASL Repeater Manager's own [`asdb.txt`](node-names.md) and [`node_info.ini`](node-status.md). Each save keeps a backup of the version before it; **Backups** lists them, to compare or restore. **Refresh** reads the file from disk again. Another file or tab, Refresh, and leaving or closing the page all ask before an unsaved edit is dropped. The file is in the address, such as `/?view=admin&tab=files&file=asdb.txt`.
- **Asterisk log:** its last 300 lines.
- **Backup:** download or restore a [settings backup](backup.md).

Every change made there, and downloading a settings backup, asks for the admin's password. A typed password stays in its tab until you open another. Set `[admin] enabled = no` in `asl-rm.ini` to turn the admin tools off: the group goes, an address of one of its tabs opens the first tab, and the rest of the Admin page stays.

## Root access

The dashboard runs as an ordinary account. Anything that needs root goes through one small script, `/usr/lib/asl-rm/asl-rm-admin`, which that account may run with `sudo` and nothing else. The helper:

- writes only `rpt.conf`, `iax.conf`, `extensions.conf`, `/etc/asl-rm/asdb.txt`, and `/etc/asl-rm/node_info.ini`, and only when the file still matches the version the editor loaded
- writes ASL Repeater Manager's own config files in `/etc/asl-rm` when restoring a settings backup, keeping each file's owner and mode
- keeps the last 20 versions of each file in `/var/backups/asl-rm` (mode 600); `apt purge asl-repeater-manager` deletes them
- refuses a file that is a symlink, and handles one save at a time
- saves and deletes announcements in the Asterisk sounds folder
- restarts the DVSwitch bridge services and ASL Repeater Manager itself, and starts the node status updater, and no other services
- schedules reboot and power off five seconds out, so the page can answer first

With the admin tools off, two narrower sudo rules let the dashboard use a part of the helper without the packaged rule: the sound actions, for [uploads with the admin tools off](announce.md#uploads-with-the-admin-tools-off), and the DVSwitch bridge restart alone, for [`[dvswitch] restart = yes`](dvswitch.md#restarting-the-bridge-with-the-admin-tools-off).

The helper's folders are fixed: `/etc/asterisk`, `/etc/asl-rm`, and `/usr/local/share/asterisk/sounds`. If `[admin] config_dir`, `[sounds] directory`, or ASL Repeater Manager's own config folder point anywhere else, the Config files and Backup tabs say so, and saving files, restoring config from a settings backup, and saving or deleting announcements are refused. The packaged unit sets `ProtectHome=yes`, so a sounds library under `/home/...` is not visible for listing or playback—keep `[sounds] directory` outside home. If ASL is installed after ASL Repeater Manager first started without `/etc/asterisk`, restart the dashboard (`sudo systemctl restart asl-rm`) so that path is remounted writable.
