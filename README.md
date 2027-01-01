# ASL Repeater Manager

**A hub and repeater dashboard for AllStarLink 3.** See who is talking, on which repeater and through which hub, and link, unlink and schedule nodes from a browser.

A fork of [SM-Elite](https://github.com/hardenedpenguin/sm-elite) by Jory A. Pratt, developed on its own since version 0.2.24. [What's different](docs/different-from-sm-elite.md)

<p align="center">
  <a href="images/network-map.png" title="Click to enlarge">
    <img src="images/network-map.png" alt="The network map: a repeater keyed up in orange, its audio flowing through a hub to the other repeaters, a DMR bridge and a partner hub, with Last heard beside it" width="800">
  </a>
  <br>
  <sub>The demo network: Ridge Hill is keyed up, and the lines show where its audio goes.</sub>
</p>

## Who it's for

- **Clubs with several repeaters.** Give each node a role, and the page draws your hubs, the repeaters in them, your partners' hubs and everyone who has dialed in. Operators move repeaters between hubs in a few clicks.
- **Owners of a single node.** Without roles, you get a card for each node, its links, and one bar to control them.
- **Members and visitors.** They can watch without logging in. A limited view hides private details on a page open to the internet.

## What it does

- **Live network map.** Every link, who is keyed up, and which way the audio flows, on a desk or a phone. [Network map](docs/features.md#network-map)
- **Control.** Link, unlink and move nodes, send DTMF, run your own commands, and undo a move. You choose which nodes each operator may control. [Users](docs/users.md)
- **Schedules.** Join a net at a set time and leave when it ends, with every repeater put back where it was. [Scheduled links](docs/scheduled-links.md), [Schedule](docs/schedule.md)
- **Announcements.** Type a message or upload a recording, then play it now or on a schedule. Polite mode waits for a quiet channel. [Announce](docs/announce.md)
- **History and stats.** Who talked, for how long and through which node; how busy each repeater and hub is; who linked what. [Last heard](docs/last-heard.md), [Stats](docs/stats.md), [Connection history](docs/connection-history.md), [Action log](docs/action-log.md)
- **Digital bridges.** Show a DMR talkgroup's callers by callsign, and keep the bridge out of links to other systems. [Bridges](docs/features.md#bridges-in-their-hub), [DVSwitch](docs/dvswitch.md)
- **Access lists.** Allow or deny nodes and callsigns, on one hub or several at once. [Who can connect](docs/features.md#who-can-connect-on-several-hubs-at-once)
- **Safer access to your nodes.** Linking a node normally takes a login that can run any Asterisk command. The optional AMI gate, a small program on the node, lets a dashboard run only the link and status commands you allow. [AMI gate](gate/README.md)
- **Your club's look.** Built-in themes, your own colors, and your logo. [Themes](docs/themes.md)

Connection history stays off until you turn it on, and so do lookups of callers' callsigns and internet providers. [All features](docs/features.md)

## Install

You need an AllStarLink 3 node on Debian 12 or 13. Download the `.deb` for your version from [Releases](https://github.com/arakasi1/asl-repeater-manager/releases), then install it:

```bash
sudo apt install ./asl-repeater-manager_*.deb12_all.deb   # Debian 12
sudo apt install ./asl-repeater-manager_*.deb13_all.deb   # Debian 13
```

The package reads your node numbers and Asterisk login from the node's own config. Open `http://<node>/asl-rm/` and create the admin account with the setup code the install prints. [Install on a node](docs/install.md) covers HTTPS, updating and removing.

To draw your network as a map, give your nodes [roles and labels](docs/configuration.md#node-roles-labels-and-operators).

### Try it first

The demo needs Python 3.11 and aiohttp (`sudo apt install python3-aiohttp`), but no node:

```bash
git clone https://github.com/arakasi1/asl-repeater-manager.git
cd asl-repeater-manager
python3 -m asl_rm --config config/hub-demo/asl-rm.ini   # a network of hubs and repeaters
python3 -m asl_rm                                       # or a single site
```

Open <http://127.0.0.1:8420/>.

## Documentation

| Page | Covers |
| --- | --- |
| **Set up** | |
| [Install on a node](docs/install.md) | the package, HTTPS, updating, removing, where files go |
| [Configuration](docs/configuration.md) | every setting |
| [Users and accounts](docs/users.md) | roles, node limits, passwords |
| [Private node names](docs/node-names.md) | naming private, IRLP and EchoLink nodes |
| [Node status block](docs/node-status.md) | weather and alerts on each node card |
| [AMI gate](gate/README.md) | installing and setting up the filter in front of a node's Asterisk login |
| [Themes](docs/themes.md) | built-in and custom themes, the site's default and logo |
| **Run it** | |
| [Announce](docs/announce.md) | speech, recordings, saved and scheduled messages |
| [Schedule](docs/schedule.md) | actions at a set time |
| [Scheduled links](docs/scheduled-links.md) | link somewhere for a set time, then put everything back |
| [DVSwitch](docs/dvswitch.md) | digital modes, networks and talkgroups |
| [Web SDR](docs/web-sdr.md) | a Web SDR's live waterfall and sound on the dashboard, and who gets it |
| [Admin](docs/admin.md) | the Admin page, config files, restarts, root access |
| [Settings backup](docs/backup.md) | saving and restoring settings, users and history |
| **Look back** | |
| [Last heard](docs/last-heard.md) | who talked, kerchunks, echoes |
| [Stats](docs/stats.md) | a day, week, month or year, beside the one before |
| [Connection history](docs/connection-history.md) | who was linked, when and for how long |
| [Action log](docs/action-log.md) | who did what on the dashboard |
| [Import activity logs](docs/import-archive.md) | history from before the dashboard |
| **Reference** | |
| [Features](docs/features.md) | each feature in detail, and how to turn it on |
| [What's different from SM-Elite](docs/different-from-sm-elite.md) | what this project adds and changes |
| [Development](docs/development.md) | demos, tests, building, releasing |

## Help and contributing

Report bugs and suggest features in [Issues](https://github.com/arakasi1/asl-repeater-manager/issues); pull requests are welcome. Volunteers run this project in their spare time, so nobody can promise support.

## Thanks

- **[SM-Elite](https://github.com/hardenedpenguin/sm-elite)** by Jory A. Pratt, which this project is built on.
- **[Allmon3](https://github.com/AllStarLink/Allmon3)** by Jason McCormick, N8EI, and the AllStarLink team, for the single poller and the split between watching a node and controlling it.
- **[AllScan](https://github.com/davidgsd/AllScan)** by David Gleason, NR9V, for favorites with live activity.
- **Supermon** by Tim Sawyer, WD6AWP, and later Paul Aidukas, KN2R, for the control bar, the `favorites.ini` format and the node status block.
- **[supermon-ng](https://github.com/hardenedpenguin/supermon-ng)**, for the node status updater and the DVSwitch layout.
- **[dvswitch_mode_switcher](https://github.com/firealarmss/dvswitch_mode_switcher)** by firealarmss, for the way to switch modes and talkgroups.
- **[Piper](https://github.com/rhasspy/piper)** by Michael Hansen and the Rhasspy project, for the voices.
- **[announcement-manager](https://github.com/n5ad/announcement-manager)** by N5AD, for ideas behind Announce.
- **[AllStarLink](https://www.allstarlink.org/)** and its volunteers, for the network and the platform.

## License

[MIT](LICENSE). Copyright 2026 Jory A. Pratt and Cody Anderson.

This project is not affiliated with or endorsed by AllStarLink, Inc. or SM-Elite. AllStarLink is a trademark of AllStarLink, Inc.
