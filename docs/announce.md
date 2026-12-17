# Announce

Operators open **Announce** in the control bar to type text and play it with Piper text-to-speech, or to play a saved sound, on this node's radio only or on this node and every connected link. When the account can control more than one node, a **Node** menu picks which local node to announce on (it starts on the control bar's local node). A saved sound can also be played by a [scheduled action](schedule.md), which on a site with node roles waits for a quiet moment too.

On a site with [node roles](fork-features.md#advanced-controls-announce-and-schedule-on-hub-menus), Announce is in each hub card's **More** menu and plays on that hub and every node linked to it. A hub often has no radio of its own, so "This node's radio only" isn't offered there, nor for a hub's **Play sound** in the [schedule](schedule.md); a repeater's starts on its own radio and offers its links too. There operators also write, upload, edit and delete the [saved messages](#saved-messages). When the root helper isn't usable (`[admin] enabled = no` without [`[sounds] uploads = yes`](#uploads-with-the-admin-page-off), or no sudoers rule), the dialog says why saving and uploading are unavailable instead of showing their controls; typed speech and saved messages still play.

**When** picks how it plays:

- **Polite** (the default) waits until nobody is talking on the node, neither on its own receiver nor on a link, and plays once it has been quiet for a moment. If the node stays busy for 5 minutes it gives up, and the [action log](action-log.md) says so. Only one announcement can wait per node at a time.
- **Priority** plays right away, on top of whoever is talking.

**A node with no radio** (`duplex = 0` in `rpt.conf`, as hubs often have) sends announcements to its links only with `linktolink = yes` in its stanza (app_rpt 3.6.0 and later). Without it, app_rpt plays them to nobody and reports no error, so the dashboard says they played. Restart Asterisk after adding it. This also applies to sounds in the [schedule](schedule.md) and to what a hub says for a [scheduled link](scheduled-links.md#what-it-says-on-the-air).

## When an outside node would hear it

What a hub plays goes to everything linked to it, through your other hubs too. On a site with [node roles](fork-features.md#hub-sounds-stay-out-of-outside-links), **Play** and **Speak** read the links first and ask before an outside node that one of your nodes dialed, such as another club's net, hears it: "1981 would hear it: Event 1 is linked to it. Play it anyway?"

- **Who doesn't count:** whoever dialed in to you. Visitors, members and your own repeaters hear it, and nothing is asked. Nor does a link still connecting, since nobody hears you over it yet.
- **Also asked about:** a link to an outside node where it can't be told who dialed, and one of your nodes that isn't answering, since who hears it there isn't known.
- **Yes** covers the nodes the question named. If another outside node is linked before the sound plays, you are asked again. A **Polite** one that waited looks again right before it plays; with nobody there to ask by then, it isn't played, and the action log says why.
- **On a repeater,** "This node's radio only" plays without asking. "This node and every connected link" goes out through its hub, so it asks as a hub does.

An outside node linked while a sound is already playing, or whose link comes up then, hears the rest of it.

## Saved messages

On a site with [node roles](fork-features.md#node-roles-labels-and-hub-membership), Announce lists **Saved messages**, each with its title, wording and length:

- **Save as message** keeps the typed text under a title, with its voice and its audio. The audio is made once, when you save. **Play** uses it and makes nothing new.
- **Edit** changes the title, the wording or the voice. New wording or a new voice makes the audio again. If that fails, the old wording and audio both stay. Anything set to play the message, such as a [scheduled action](schedule.md), plays the new wording from then on.
- **Uploads** get a title too. They have no wording, and neither do sounds saved before messages were kept; the list says so. Typing wording for one in **Edit** replaces its audio with speech.
- **Saving or uploading under a title that is already there** asks whether to replace that message.
- **Who may:** operators and admins, for any message and not only their own. An account limited to certain nodes can play only on those, but messages are shared by the whole site: when it edits, replaces or deletes one, that also reaches the scheduled actions and scheduled link alerts that play it on other nodes.
- **If the audio and the wording don't belong together,** the list says so: the audio is missing after a [settings backup](backup.md) was restored on another machine, which brings back the wording but no audio, or someone changed the file by hand. **Edit**, then **Save**, makes it again.

The audio is a file in the sounds folder, named after the title the message was first saved with ("Club meeting" is `announcements/club-meeting`). The name stays when the title changes, and the [schedule](schedule.md) lists the message by it. The `/usr/local/share/asterisk/sounds` folder's own sounds are listed after the messages and can only be played.

## Saving and uploading sounds

This is for a site without node roles; with them, see [Saved messages](#saved-messages). The file format, the limits and the conversion are the same on both.

Admins can save typed text as an announcement, or upload their own recording: pick an MP3 or WAV file (up to 20 MB and 10 minutes), give it a name of lowercase letters, numbers, `-`, and `_`, and press **Upload**. Both kinds land in `/usr/local/share/asterisk/sounds/announcements/` as 8 kHz mu-law, show up in the list of saved sounds, and can be deleted there. Uploading a name that already exists replaces it after asking.

Uploads are converted by `sox` as the dashboard's own account, with limits on CPU time, memory, and output size, so a broken or hostile file cannot reach anything beyond that conversion. Only the converted audio goes through the [root helper](admin.md#root-access) into the sounds folder. Each upload is recorded in the action log with the original file name.

### Uploads with the Admin page off

On a site with node roles, `uploads = yes` in the `[sounds]` section of `smelite.ini` offers saving, uploading, editing and deleting messages while `[admin] enabled = no` keeps the Admin page off. It is off by default, and with both off the server refuses them too. The root helper still writes the files, so it needs a sudo rule. If you removed the packaged `/etc/sudoers.d/sm-elite`, this narrower one, in a file of its own such as `/etc/sudoers.d/sm-elite-sounds` (mode 0440), allows only the sound actions, not config edits, reboot or power off:

```
smelite ALL=(root) NOPASSWD: /usr/lib/sm-elite/smelite-admin check, /usr/lib/sm-elite/smelite-admin sound-save *, /usr/lib/sm-elite/smelite-admin sound-delete *
```

Check it with `visudo -c`, then restart SM-Elite to load the setting.

## Requirements

- Uploads need `sox` and `libsox-fmt-mp3` (for MP3). The package recommends both, so a normal `apt install` brings them in.
- Text-to-speech needs `piper` and `sox` and at least one voice in `/var/lib/piper-tts`. Without them the Announce dialog still plays and uploads sounds.

The paths, voices folder, and the longest text allowed are in the `[sounds]` section of [`smelite.ini`](configuration.md).
