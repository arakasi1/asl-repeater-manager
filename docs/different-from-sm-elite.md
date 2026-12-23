# What's different from SM-Elite

ASL Repeater Manager is a fork of [SM-Elite](https://github.com/hardenedpenguin/sm-elite) by Jory A. Pratt. It started from SM-Elite 0.2.24 and has been developed on its own since, so this page compares it with that version. SM-Elite has moved on too: see its own page for what it does today.

## In short

SM-Elite shows and controls the nodes of one site. ASL Repeater Manager does that too, and adds a view of a whole network: hubs, the repeaters in them, partners' hubs, digital bridges, and the people who dial in.

## What it adds

| Area | What's new |
| --- | --- |
| Network | a [live map](features.md#network-map) of hubs, repeaters and links; [verbs](features.md#manager-verbs-link-to-add-remove-disconnect-undo) to link, move and undo; [bridges](features.md#bridges-in-their-hub) and [open hubs](features.md#open-hubs) |
| Schedules | [scheduled links](scheduled-links.md) that put each node back when they end; [scheduled messages](features.md#scheduled-messages-in-announce) |
| Announcements | [saved messages](features.md#saved-messages-in-announce), with [blanks to fill in](features.md#messages-with-blanks-to-fill-in) |
| History | the [Stats page](stats.md), [connection history](connection-history.md), [QSOs](features.md#key-ups-and-qsos), and an [import](import-archive.md) of older activity logs |
| Watching | a [limited view](features.md#public--limited) for a page open to the internet |
| Look | the [Daylight theme](features.md#daylight-theme-site-stylesheet-theme-fonts-and-phone-layout), site themes, a site stylesheet and logo, and a layout for phones |

The network features appear once you give nodes a role. A site with no roles keeps the plain node cards.

## What it changes for every site

- **Settings, Admin and History** replace the older menus. [Settings](features.md#settings-as-one-popup-general-change), [Admin](features.md#the-admin-page-general-change), [History](features.md#the-history-page-general-change)
- **Linking asks first.** [A question before every link](features.md#a-question-before-every-link-general-fix)
- **Speech needs asl3-tts 3.0 or later.** [Speech](features.md#speech-from-asl3-tts-3-general-change)

[Features](features.md) marks every other change that reaches all sites as a *general fix* or *general change*.

## Names

The two don't share packages, folders or services, but both listen on port 8420, so run only one at a time. Installing ASL Repeater Manager doesn't bring over an SM-Elite site's settings. A [settings backup](backup.md) made with SM-Elite 0.2.24 does restore.
