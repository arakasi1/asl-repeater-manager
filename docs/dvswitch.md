# DVSwitch

For a node with a DVSwitch bridge (Analog_Bridge and MMDVM_Bridge), edit `/etc/asl-rm/dvswitch.ini` (the package puts a commented copy there):

```ini
[node 1999]
abinfo = /tmp/ABInfo_34001.json

[network brandmeister]
label = BrandMeister
password = your-hotspot-password
server = 3102.master.brandmeister.network
port = 62031

[mode DMR]
BM Texas = @brandmeister 3148
BM Parrot = @brandmeister 9990#

[mode YSF]
America Link = americalink.hamfm.com:42000
```

A DVSwitch button then appears in the control bar for that node. ASL Repeater Manager talks to Analog_Bridge directly on the control port listed in its ABInfo file, the same messages `dvswitch.sh` sends, so it needs no shell scripts. Hotspot passwords stay in `dvswitch.ini` (readable only by root and the dashboard's group); the browser sees talkgroup names only, and talkgroups typed by hand cannot contain a password. Operators can switch modes and talkgroups; admins can also restart the `mmdvm_bridge*` and `analog_bridge*` services (second instances such as `analog_bridge2` included).

The panel names the talkgroup the bridge was last tuned to. A DMR bridge that nothing has tuned since Analog_Bridge started is on the `txTg` in its `Analog_Bridge.ini`, and the panel names that. In the other modes it says "not tuned" until something tunes the bridge.

## Tuning for admins only

A bridge that should stay on one talkgroup, such as one that carries a talkgroup into a hub, can keep mode and talkgroup changes for admins:

```ini
[node 1988]
tuning = admin
```

Operators then see the DVSwitch panel with the bridge's mode, talkgroup and whether it is answering, but no mode tabs, talkgroup list or Tune box, and the server refuses their mode and tune requests. Admins can still do everything. This is a deliberate exception to operators getting every day-to-day function: putting the bridge on a talkgroup that is already bridged elsewhere is how a loop gets made. `tuning` is `operator` (the default) or `admin`; any other value is an error in `dvswitch.ini`, so a mistyped value never leaves tuning open. The key itself must be spelled `tuning`, in lower case.

**Coming from supermon-ng:** when `/etc/supermon-ng/user_files/dvswitch_config.yml` exists, installing or upgrading the package writes `dvswitch.ini` from it: credential profiles become `[network]` sections, and every mode's talkgroups carry over. Each node with `rxchannel = USRP/127.0.0.1:<port>:...` in rpt.conf gets a `[node N]` section pointing at `/tmp/ABInfo_<port>.json` and the DVSwitch.ini next to the matching Analog_Bridge.ini (for example `/etc/dvswitch/2/` for a second bridge). This happens once, and only while `dvswitch.ini` has no `[node N]` section; the previous file is kept as `dvswitch.ini.before-import`. Per-node `dvswitch_config_<node>.yml` lists are not imported.

## A bridge's card

A node with `role = bridge` in `nodes.ini` (one that carries a talkgroup into a hub) and a `[node N]` section here shows its mode and talkgroup on its card, "DMR 64999", or **DVSwitch not answering** when Analog_Bridge's status file can't be read, with an RX lamp lit while someone on the talkgroup talks into the hub. The talkgroup is the number of the list row it is tuned to (the alias when the row has none). A target set some other way shows as itself only when it is a plain talkgroup (letters, digits, `#` and `*`, up to 16), and otherwise as "(custom)", so a password or host typed into Analog_Bridge never reaches the page. Operators and admins who may control the bridge open this panel with **DVSwitch…** in the card's ⋯, which also [links and disconnects it](features.md#a-bridges-own-menu). Someone who isn't logged in under `public = limited` sees the mode and talkgroup only. See [Features](features.md#a-bridges-talkgroup-on-its-card). What the bridge carries in general, and the network it links to, are written in `nodes.ini` instead (`network`, `carries`, `bridged_to`; [what a bridge carries](features.md#what-a-bridge-carries)).

With `talkers` in the bridge's section of `nodes.ini`, that line says who is talking while they talk, "N0CALL via DMR", from MMDVM_Bridge's log ([digital talkers](features.md#digital-talkers-on-a-bridge)).

## Restarting the bridge with the admin tools off

**Restart bridge services** goes through the [root helper](admin.md#root-access), so it normally needs `[admin] enabled = yes`. A server that keeps the admin tools off, and perhaps removes the packaged `/etc/sudoers.d/asl-rm`, can still give admins the restart with a narrower sudo rule that allows the bridge restart and nothing else. Off by default. To turn it on:

1. Install the rule the package ships, and check it:

   ```
   sudo install -m 0440 -o root -g root /usr/share/asl-rm/examples/sudoers-bridge-restart /etc/sudoers.d/asl-rm-bridge-restart
   sudo visudo -c
   ```

   It holds one line. sudo matches the listed argument exactly, so no other helper action, and no extra argument, gets through:

   ```
   asl-rm ALL=(root) NOPASSWD: /usr/lib/asl-rm/asl-rm-admin bridge-restart
   ```

2. Set `restart = yes` in the `[dvswitch]` section of `asl-rm.ini`, then restart the dashboard (`sudo systemctl restart asl-rm`).

Admins then get the button; operators never do. The setting opens nothing else: the admin tools, reboot and power off still need `[admin] enabled = yes`, and saving sounds needs that or [`[sounds] uploads`](announce.md#uploads-with-the-admin-tools-off). With neither the admin tools nor this setting on, the button stays hidden.
