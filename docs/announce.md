# Announce

Operators open **Announce** in the control bar to type text and play it with Piper text-to-speech, or to play a saved sound, on this node's radio only or on this node and every connected link. When the account can control more than one node, a **Node** menu picks which local node to announce on (it starts on the control bar's local node). A saved sound can also be played by a [scheduled action](schedule.md); on a site with node roles operators [schedule messages](#scheduling-a-message) right here, and those are Polite or Priority too.

On a site with [node roles](features.md#advanced-controls-and-announce-on-hub-menus), Announce is in each hub card's **More** menu (with the network map on, the **⋯** of its [hub box](features.md#network-map-the-hub-box)) and plays on that hub and every node linked to it. A hub often has no radio of its own, so "This node's radio only" isn't offered there, nor for a hub's **Play sound** in the [schedule](schedule.md); a repeater's **Play sound** there starts on its own radio and offers its links too, but on a repeater that isn't on the dashboard's own Asterisk only [messages with wording on its own radio](schedule.md#what-the-result-says). [Announce on a repeater](#on-one-repeater) is in the repeater's **⋯**. On both, operators [schedule](#scheduling-a-message) the [saved messages](#saved-messages); on a hub they also write, upload, edit and delete them. When the root helper isn't usable (`[admin] enabled = no` without [`[sounds] uploads = yes`](#uploads-with-the-admin-tools-off), or no sudoers rule), the dialog says why saving and uploading are unavailable instead of showing their controls; typed speech and saved messages still play.

**When** picks how it plays:

- **Polite** (the default) waits until nobody is talking on the node, neither on its own receiver nor on a link, and plays once it has been quiet for a moment. If the node stays busy for 5 minutes it gives up, and the [action log](action-log.md) says so. Only one announcement can wait per node at a time.
- **Priority** plays right away, on top of whoever is talking.

**Speed** is how fast typed text is spoken: **Normal** is the voice's own speed, and **Slower** and **Faster** are a step either way. It doesn't change recordings or the standard alerts of scheduled links.

**A node with no radio** (`duplex = 0` in `rpt.conf`, as hubs often have) sends announcements to its links only with `linktolink = yes` in its stanza (app_rpt 3.6.0 and later). Without it, app_rpt plays them to nobody and reports no error, so the dashboard says they played. Restart Asterisk after adding it. This also applies to sounds in the [schedule](schedule.md) and to what a hub says for a [scheduled link](scheduled-links.md#what-it-says-on-the-air).

## On one repeater

On a site with [node roles](features.md#node-roles-labels-and-hub-membership), **Announce** is also in each repeater's **⋯** menu, for the people who may control that repeater. It plays on that repeater's own radio and nowhere else, also when the repeater is linked to a hub. To reach every linked repeater, announce on the hub.

It has **Speak** and **Play**, and [**Schedule…** and **Coming up**](#scheduling-a-message) for messages that play there at a set time. Messages are saved, edited, uploaded and deleted in a hub's Announce. The [opener, closer](#opener-closer-and-callsign) and [blanks](#blanks-to-fill-in) work as on a hub, with the repeater's own club name and callsign.

**A repeater on the dashboard's own Asterisk** plays all there is, in any voice and speed.

**A repeater with its own Asterisk elsewhere** needs [`allstar-ami-gate`](https://github.com/arakasi1/asl-repeater-manager/blob/main/gate/README.md) in front of it, with `[speak]` turned on there and `mode = write` for the dashboard's login. It is what [a scheduled link's alerts](scheduled-links.md#what-it-says-on-the-air) use too, and nothing is set on the dashboard. There:

- **The repeater makes the speech itself,** in the one voice set on it, so Voice and Speed aren't shown. That takes a few seconds, up to a minute on a slow machine, and longer while it makes an alert first, since it makes one text at a time. After 80 seconds the dashboard gives up, and says so.
- **Saved messages with wording** are spoken from their wording. Recordings can't play there, so they are left out of the list, and a line says how many.
- **The length limit** is the gate's, 300 characters unless it is set otherwise. It counts QST and callsigns as they are spelled out, so "N0CALL" is 16 characters. The gate takes letters, digits and common punctuation only; anything else is refused before it is sent, and so is a text that is too long.
- **Polite** makes the speech first, then waits until nobody is talking, for up to 5 minutes. **Priority** plays as soon as the speech is made. With `holdofftelem = 1` in the node's `rpt.conf`, app_rpt itself may hold a Priority one until nobody is talking.
- **When the gate refuses or doesn't answer,** the dialog gives its reason. If it stops answering just as the text should play, the dialog says that it isn't known whether it played. The [action log](action-log.md) has the words with the reason.

**A repeater that can't speak** has the menu item too, and the dialog says why: there is no gate, the gate is an older one, speech is off there, the login is read-only, or it doesn't answer. The gate is asked each time you open the dialog. While it doesn't answer, saved messages are still listed, to be scheduled.

## When an outside node would hear it

What a hub plays goes to everything linked to it, through your other hubs too. On a site with [node roles](features.md#hub-sounds-stay-out-of-outside-links), **Play** and **Speak** read the links first and ask before an outside node that one of your nodes dialed, such as another club's net, hears it: "1981 would hear it: Event 1 is linked to it. Play it anyway?"

- **Who doesn't count:** whoever dialed in to you. Visitors, members and your own repeaters hear it, and nothing is asked. Nor does a link still connecting, since nobody hears you over it yet.
- **Also asked about:** a link to an outside node where it can't be told who dialed, and one of your nodes that isn't answering, since who hears it there isn't known.
- **Yes** covers the nodes the question named. If another outside node is linked before the sound plays, you are asked again. A **Polite** one that waited looks again right before it plays; with nobody there to ask by then, it isn't played, and the action log says why.
- **On a repeater,** Announce plays on its own radio only, so nothing is asked.

An outside node linked while a sound is already playing, or whose link comes up then, hears the rest of it.

## Saved messages

On a site with [node roles](features.md#node-roles-labels-and-hub-membership), Announce lists **Saved messages**, each with its title, wording and length:

- **Save as message** keeps the typed text under a title, with its voice, its speed and its audio. The audio is made once, when you save. **Play** uses it and makes nothing new.
- **Edit** changes the title, the wording, the voice or the speed. Anything but a new title makes the audio again. If that fails, the old wording and audio both stay. Anything set to play the message plays the new wording from then on, and the editor lists where it is [scheduled](#scheduling-a-message). It says so when a hub or repeater there can't say the new wording, naming the missing setting, for those your account may control. Whether a repeater's gate can say it [shows once it is saved](#on-a-repeater-behind-a-gate).
- **Delete** removes the message and everything scheduled of it, on every node. If it is scheduled, it asks first and names each schedule.
- **Uploads** get a title too. They have no wording, and neither do sounds saved before messages were kept; the list says so. Typing wording for one in **Edit** replaces its audio with speech.
- **The wording in the list** is what the message says on the node Announce is open on, with [that node's club name and callsign](#opener-closer-and-callsign) filled in.
- **Saving or uploading under a title that is already there** asks whether to replace that message, and names where it is scheduled.
- **Who may:** operators and admins, for any message and not only their own. An account limited to certain nodes can play only on those, but messages are shared by the whole site: when it edits, replaces or deletes one, that also reaches the schedules and scheduled link alerts that play it on other nodes. The question before a delete names those schedules too.
- **If the audio and the wording don't belong together,** the list says so: the audio is missing after a [settings backup](backup.md) was restored on another machine, which brings back the wording but no audio, or someone changed the file by hand. The message still plays: it is spoken from its wording, in its voice, with **Play**, on its schedule and in the alert of a [scheduled link](scheduled-links.md#what-it-says-on-the-air) alike, and never from the old audio. The first play after that takes a moment longer. **Edit**, then **Save**, makes the file again. Without text-to-speech it is refused with that reason. A recording has no wording, so one whose file is missing can't play until it is uploaded again.
- **If a message's voice is no longer installed,** the audio it already has still plays. Speech that has to be made anew uses the [default voice](#voices), and the list says so. Changing the wording takes picking an installed voice, or [installing the old one again](#voices).

The audio is a file in the sounds folder, named after the title the message was first saved with ("Club meeting" is `announcements/club-meeting`). The name stays when the title changes, and the [schedule](schedule.md) lists the message by it. The `/usr/local/share/asterisk/sounds` folder's own sounds are listed after the messages and can only be played.

## Opener, closer and callsign

On a site with node roles, a new message can start with an opener and a closer already in the text box. They are plain text with the club name and callsign of the node Announce is on already in it, such as "QST from the Hub Demo Radio Club. … This is N0HUB.", and follow the **Node** menu until you type. Change them, delete them, or type over the "…", which the first click in the box selects. Nothing is added that you can't see, and editing a saved message never puts them back.

For one saved message that plays on hubs of different clubs, write `{club}` and `{callsign}` instead of the names: they stand for the club name and callsign of the node the message plays on. A message with a name typed out says that name on every hub. Where it says another hub's callsign and not the hub's own, the list, the preview and the **Schedule…** form warn about it, for the hubs you may control, but it can still be played.

Set both in `nodes.ini`, and the text a new message starts with in `asl-rm.ini` (a node's own `message_template` wins over it):

```ini
; asl-rm.ini
[sounds]
message_template = QST from the {club}. … This is {callsign}.

; nodes.ini
[1993]
role = hub
club = Hub Demo Radio Club
callsign = N0HUB
```

Restart the dashboard to load them. With no template, the box starts empty.

`club` and `callsign` belong in the sections of your repeaters too: [Announce on a repeater](#on-one-repeater) and the alerts of its [scheduled links](scheduled-links.md#your-own-words) name them, and their standard messages end with the callsign. Nothing is changed on the repeater itself.

- **The preview** under the box shows the exact words for the node Announce is on when the text has a blank: "On Hub it says: QST from the Hub Demo Radio Club. … This is N0HUB." It follows the **Node** menu, and the editor has one too.
- **A node with no club name or callsign set** can't say a message that needs it. The page names the missing setting, and the server refuses to play, speak or save it there. It can't be [scheduled](#scheduling-a-message) there either, and one that was scheduled before the setting went fails with that reason and a **⚠**, and so does the alert of a [scheduled link](scheduled-links.md#what-it-says-on-the-air).
- **The length limit** (`max_chars`) counts the finished words, so a message can fit on one hub and be too long on another.
- **No callsign in it?** The page says so, and you can still save and play it. It looks for a callsign in capitals, or any node's `callsign`.
- **The voice spells** QST and callsigns letter by letter, in typed speech and saved messages. The page, the list and the action log show them as written. Besides every node's `callsign`, it knows the usual forms of a callsign in capitals, such as N0HUB or KA0XYZ; "room 2B", "MP3" and dates are read as usual. A message saved before this was added is spelled once its wording or voice is changed.
- **The audio** of such a message is made once for each different finished wording, the first time it plays on a hub, and used again after that, also after a restart. New wording or a changed setting makes new audio, and audio no message uses any more is removed. It is kept in `message-audio/` in the data folder and needs no root helper. The message's file in the sounds folder says what it says on the node it was saved on, for anything outside the dashboard that plays it by name. The message plays without it too.

## Blanks to fill in

On a site with node roles, a message can have blanks for what changes each time, such as "{event} is tonight at {time}. This is {callsign}." Write a name of up to 30 characters between `{` and `}`. Every blank but `{club}` and `{callsign}`, which [come from the node](#opener-closer-and-callsign), is filled in by whoever plays or schedules the message. The saved message keeps its blanks for the next time.

- **The list** names a message's blanks and shows no length for it, since there is no audio until they are filled in.
- **Play…** asks for each blank once, even if it stands in the text twice, and shows the finished words as you type. **Speak** asks the same way when the typed text has blanks.
- **Schedule…** asks too, and the schedule keeps what you filled in. Two schedules of one message can say different things. Coming up shows the finished words of each.
- **Nothing plays with a blank left empty.** The server refuses to play, speak, schedule or resume it, and names the blank. What you fill in can't have `{` or `}` in it.
- **The length limit** counts the finished words. Saving refuses only a text that would be too long whatever is filled in.
- **A brace that isn't part of a blank,** such as `{event` or `{}`, can't be saved or spoken; the page says how to write one.
- **Editing a message that is scheduled:** each schedule keeps its words, and they go into the new wording. The editor shows what each one will say. A new blank is refused while something scheduled has nothing filled in for it: remove that from the schedule first, save, and schedule it again.
- **Where nobody can be asked,** it isn't offered: in [Schedule in Admin](schedule.md) and in the alerts of [scheduled links](scheduled-links.md#what-it-says-on-the-air), whose own words have [blanks the link fills in](scheduled-links.md#your-own-words) instead. An alert set to a message that gets a blank later doesn't play, and raises a **⚠** that names the blank.
- **A message saved before blanks were added** with a name in braces has a blank now. If it is scheduled, it fails with that reason and a **⚠** until you remove it and schedule it again. One with a stray brace plays as before until its wording is changed.

The speech for a schedule is made for the first time it plays, for a Priority one in the minute before, and kept until nothing scheduled says it any more. A repeater [behind a gate](#on-a-repeater-behind-a-gate) makes it anew each time. The speech for a single play isn't kept. Such a message has no file in the sounds folder.

## Scheduling a message

On a site with [node roles](features.md#node-roles-labels-and-hub-membership), operators and admins press **Schedule…** on a saved message to set when it plays:

- **Fill in:** one field for each of the message's [blanks](#blanks-to-fill-in), when it has any.
- **Play on:** the hub or repeater Announce was opened on, or another one your account may control. On a hub it plays there and on every connected link. On a repeater it plays on that repeater's own radio and nowhere else, whether or not it is linked. One schedule is for one of them, so schedule the message again for another. A partner's hub is offered like any other hub, and a bridge isn't. On a repeater that isn't on the dashboard's own Asterisk, see [below](#on-a-repeater-behind-a-gate).
- **On Hub it says:** the [finished wording](#opener-closer-and-callsign) for the hub or repeater you pick. If it has no club name or callsign set and the message needs one, the form says so and it can't be scheduled there.
- **Days:** once on a date, every week on the days you pick, or [every month](#every-month). All but once can have a last date, if it should end by itself. It still plays on the last date.
- **Times, 24-hour:** one or more a day, up to 48, picked from menus that don't change with your browser's language, so 7 in the evening is always 19:00. They are on the clock of the machine the dashboard runs on, whose time zone the form names.
- **If someone is talking:** **Polite** (the default) waits until nobody is, for up to 5 minutes. **Priority** plays at the set time, on top of whoever is talking.
- **It will play** lists the next dates and times as you pick, worked out by the server with the rule the schedule itself runs by, so a wrong day or hour is easy to see before you save. When the clocks go forward, a time in the skipped hour is shown, and plays, as they jump; when they go back, a time in the repeated hour plays once.

When its time comes, a Polite one waits until nobody is talking and fails if the hub or repeater stays busy for 5 minutes. A Priority one plays then, within the 10 seconds that every scheduled action can take, except on a repeater where [an alert goes first](#after-a-scheduled-links-alert); if its speech has to be made, that is done in the minute before. With `holdofftelem = 1` in the node's `rpt.conf`, app_rpt itself may hold it until nobody is talking. Either plays the wording the message has by then, and doesn't play if someone pauses, edits or removes it while it waits or its speech is made. New wording doesn't make a Polite one wait for longer than those 5 minutes. On a hub, either is skipped while [an outside node would hear it](#when-an-outside-node-would-hear-it): nobody is there to ask. On a repeater's own radio nobody else hears it, so it plays. A skipped one isn't played later. Two times so close together that the first is still waiting play as one.

### On a repeater behind a gate

A repeater with its own Asterisk elsewhere speaks a scheduled message through its gate, in its own voice, as it does with [Announce](#on-one-repeater). It needs a gate that can speak, and nothing else is set up for it.

- **Only messages with wording** can be scheduled there: the dashboard's recordings aren't on that machine. The gate's length limit counts, with callsigns spelled out.
- **The gate is asked** when you schedule or resume a message. When it says that it can't speak, or the message is too long for it, you are told why and nothing is saved. When it doesn't answer, the message is scheduled all the same, and you are told that it couldn't be checked. Listing, pausing and removing work without the gate.
- **New wording for a message that is scheduled there** is saved whether or not the repeater can say it, since the message may play on hubs too. The gates of all those repeaters are asked at once, and Announce then names each that can't say it, with the reason, and each that didn't answer, among the repeaters your account may control. The same goes for saving a new message, or uploading a recording, over one that is scheduled. A message that isn't changed again fails there with a **⚠** when it comes due.
- **A problem that may pass is tried again** until 5 minutes after the set time: the gate doesn't answer, is making another text, has too many texts waiting, or lost its connection to Asterisk. A Polite one's wait for a quiet moment is part of those 5 minutes. After that it fails, and nothing plays later.
- **Any other problem fails at once,** such as speech turned off at the gate, or a missing callsign.
- **When the gate stops answering just as the message should play,** it isn't sent again, so that nobody hears it twice. The result says that it isn't known whether it played.

### After a scheduled link's alert

On a repeater, a scheduled message and the [alerts of scheduled links](scheduled-links.md#what-it-says-on-the-air) take turns, and so do two messages. The alert goes first: a message waits while one is due or playing, a Priority one too, and doesn't start when it would still be playing as one comes due. It waits until 5 minutes after its set time at most, and then fails with a **⚠** that names the reason. Hubs, other repeaters and Announce by hand don't wait.

### Every month

- **By weekday:** pick a weekday and which of the month's: 1st, 2nd, 3rd, 4th or last, one or more of them. Last is the 5th in a month that has five and the 4th in any other, so with 4th and last both picked it plays twice in a month with five, and once in a month with four.
- **By date:** pick a day of the month, 1 to 31. A month without that day is skipped, and the form says so: the 31st plays in seven months of the year.
- **Play it:** on that day, or up to 28 days before. The days are counted back from the day you picked, into the month before if need be, so the day before the 2nd Saturday is right also in a month where that isn't the 2nd Friday. The last date is about the day it plays, not the day it is counted back from.

Two examples:

- For a meeting on the 3rd Wednesday at 19:00, pick By weekday, 3rd and Wednesday, and the times 12:00, 15:00 and 18:00.
- For a meeting on the 2nd Saturday, announced that day and the day before, schedule the message twice: once on that day, and once 1 day before. The second reads "2nd Saturday, 1 day before, at 12:00 and 18:00".

### Coming up

**Coming up**, below the messages, lists what is scheduled on that hub or repeater, the next first, with the words it says there, its next time and how the last one went. Priority ones are marked. Any operator who may control it can **Pause**, **Resume** or **Remove** any of them, whoever added it. To change the days, the times or what was filled in, remove it and schedule the message again. A paused one can be resumed only if its message can be said there, as far as that can be [checked](#on-a-repeater-behind-a-gate). A one-time message that has played, or one past its last date, stays at the end of the list as done until someone removes it. A repeater that can't speak still shows what is scheduled there, so that it can be removed.

A scheduled message plays with the permissions of the person who added it. If their account is removed, or may no longer control the hub or repeater, it is skipped, and the list says so.

If one fails, the hub's card or the repeater's tile shows a **⚠** to operators and admins who may control it. Click it to open Announce at Coming up, which clears it for you. One that someone pauses or removes while it waits for a quiet moment doesn't play, and raises none; the [action log](action-log.md) says so.

Admins see the same schedules in [Schedule in Admin](schedule.md), beside every other scheduled action. A saved message an admin set to play on a hub there, or on a repeater's own radio, is listed in Coming up too. One that goes to a repeater's links stays with admins.

## Saving and uploading sounds

This is for a site without node roles; with them, see [Saved messages](#saved-messages). The file format, the limits and the conversion are the same on both.

Admins can save typed text as an announcement, or upload their own recording: pick an MP3 or WAV file (up to 20 MB and 10 minutes), give it a name of lowercase letters, numbers, `-`, and `_`, and press **Upload**. Both kinds land in `/usr/local/share/asterisk/sounds/announcements/` as 8 kHz mu-law, show up in the list of saved sounds, and can be deleted there. Uploading a name that already exists replaces it after asking.

Uploads are converted by `sox` as the dashboard's own account, with limits on CPU time, memory, and output size, so a broken or hostile file cannot reach anything beyond that conversion. Only the converted audio goes through the [root helper](admin.md#root-access) into the sounds folder. Each upload is recorded in the action log with the original file name.

### Uploads with the admin tools off

On a site with node roles, `uploads = yes` in the `[sounds]` section of `asl-rm.ini` offers saving, uploading, editing and deleting messages while `[admin] enabled = no` keeps the admin tools off. It is off by default, and with both off the server refuses them too. The root helper still writes the files, so it needs a sudo rule. If you removed the packaged `/etc/sudoers.d/asl-rm`, this narrower one, in a file of its own such as `/etc/sudoers.d/asl-rm-sounds` (mode 0440), allows only the sound actions, not config edits, reboot or power off:

```
asl-rm ALL=(root) NOPASSWD: /usr/lib/asl-rm/asl-rm-admin check, /usr/lib/asl-rm/asl-rm-admin sound-save *, /usr/lib/asl-rm/asl-rm-admin sound-delete *
```

Check it with `visudo -c`, then restart ASL Repeater Manager to load the setting.

## Requirements

- Uploads need `sox` and `libsox-fmt-mp3` (for MP3). The package recommends both, so a normal `apt install` brings them in.
- Text-to-speech needs AllStarLink's [`asl3-tts`](https://github.com/AllStarLink/asl3-tts) 3.0 or later, `sox`, and at least one voice in `/var/lib/piper-tts`. Without them the Announce dialog still plays and uploads sounds. Version 2.0 and older don't work: speech is made by the new version's `asl-tts`.

### Voices

`asl3-tts` brings one voice, `en_US-kristin-medium`; `sudo apt install asl3-tts-voice-john` adds a male one. More come with `asl-tts-voice`. For example, this brings back the voice of version 2.0, which 3.0 no longer includes:

```bash
sudo asl-tts-voice install en_US-amy-low
```

**The default voice** is the one Announce starts with, and the one that speaks where nobody picks a voice: the alerts of [scheduled links](scheduled-links.md#what-it-says-on-the-air) on the dashboard's own machine, and a message whose voice is gone. It is the first installed voice by name, so a new voice can take its place. To choose it, set this in `asl-rm.ini` and restart the dashboard:

```ini
[sounds]
default_voice = en_US-kristin-medium
```

The speed, speaker and default voice in `/etc/asl3-tts/asl3-tts.conf` aren't used: Announce always names the voice. Its volume and the pause between sentences are.

Speech is made on the node itself. The library `asl3-tts` uses for it can collect usage data for Microsoft; Announce turns that off.

The paths, voices folder, and the longest text allowed are in the `[sounds]` section of [`asl-rm.ini`](configuration.md).
