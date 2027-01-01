# Settings backup

Admins find **Backup** on the [Admin page](admin.md#admin-tools), under **Maintenance**, where the admin tools are on. **Download backup** saves one `.tar.gz` holding:

- ASL Repeater Manager's config folder: `asl-rm.ini`, `nodes.ini`, `commands.ini`, `dvswitch.ini`, `node_info.ini`, `asdb.txt`, and the `favorites*.ini` files
- the users, scheduled actions, [scheduled links](scheduled-links.md), the titles and wording of [saved messages](announce.md#saved-messages) (not their audio), site theme, site themes, [site logo](themes.md#site-logo) and [Web SDR bookmarks](web-sdr.md#bookmarks) (`asl-rm.db`, `schedule.db`, `scheduled_links.db`, `messages.db`), with login sessions left out
- the last heard list, the daily totals with the [summaries of scheduled link runs](scheduled-links.md#what-was-heard-during-each-run), the connection history and the action log (`history.db`, `totals.db`, `sessions.db`, `actions.db`)

The file holds the AMI and hotspot passwords and the login password hashes, so keep it somewhere private.

To restore, choose a backup file. The page shows where and when it was made and what it holds, then you tick the parts to bring back:

- **Config files** are written through the [root helper](admin.md#root-access), each replaced file first copied to `/var/backups/asl-rm`, and ASL Repeater Manager restarts a few seconds later to load them. Check `nodes.ini` and `asl-rm.ini` when moving to a different node.
- **Users and scheduled actions** replace every account and schedule, and log everyone out, you included. Log back in with an account from the backup. A backup whose accounts include no admin is refused. The site theme, site themes and site logo go back to what they were too, so restoring a backup made before the site had a logo takes the logo away; upload it again afterward. So do the Web SDR's bookmarks: a backup made before there were any leaves the list empty. Theme picks are kept in each browser, so they stay: a browser that has applied a [theme reset](themes.md) ignores an older one from the backup. Saved messages get back their titles and wording; where the audio on this machine isn't the one made from it, Announce says so and speaks the message from its wording when it plays, and editing and saving it makes the audio again. A recording without its file has to be uploaded again. What a message with [a club name or callsign](announce.md#opener-closer-and-callsign) says on each node is spoken again when it next plays there. Scheduled links come back without any run that was in progress when the backup was made, and one in progress now still ends and puts its node back.
- **Last heard, daily totals, connection history and the action log** replace those lists, and today's counts are recounted from the restored Last heard. Daily totals from an older version are [converted](features.md#key-ups-and-kerchunks-counted-apart) as they come in, as when the service upgrades. A scheduled link's run in progress is still summarized when it ends, from what the restored Last heard holds of it. [Connection history](connection-history.md) holds IP addresses when it is on.

A backup made before 1.0.0, when the project was called SM-Elite, restores too: its files and folders take today's names.

Restoring is recorded in the [action log](action-log.md).
