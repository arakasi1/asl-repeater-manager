# Schedule

Operators open **Schedule** in the control bar to add an action: pick the node, the action (connect, monitor, local monitor, disconnect, disconnect all, play a saved sound, or a command from `commands.ini`), the time, and either the days of the week it repeats on or a single date. A Tuesday net might be a permanent connect to the net's hub at 19:55 and a disconnect at 21:05; a special event net can run once on its date.

On a site with [node roles](fork-features.md#advanced-controls-announce-and-schedule-on-hub-menus), Schedule is in each hub card's **More** menu and opens with that hub picked as the node. There, Disconnect all, Monitor, Local monitor and commands from `commands.ini` are for admins only: operators aren't offered them and can't add, Run now, pause or resume one, and one an operator added earlier is skipped when it comes due.

- Times use the clock and time zone of the machine the dashboard runs on, shown at the top of the dialog. A node on another machine, or in another time zone, doesn't change them.
- Under each action's days and time, the list shows its next run, for example "next: Sun Dec 20, 19:45 MST", on the same clock. A paused action, or a one-time action whose time has passed, shows none.
- Each action runs with the permissions of the user who added or last edited it, at the moment it runs. Removing that user, or limiting them to other nodes, stops their scheduled actions; the last run column then says why it was skipped.
- Operators see and manage the scheduled actions on the nodes they may control; admins see all of them.
- Edit loads an action back into the form; saving it turns the action on again and keeps its last run.
- Pause keeps an action without running it, and Run now runs it once straight away.
- A one-time action pauses itself after it runs. Edit it to give it a new date.
- An action whose time passes while SM-Elite is stopped is skipped; it runs again at its next time.
- When daylight saving time starts, actions set in the skipped hour run as the clocks jump forward; when it ends, actions in the repeated hour run once.
- On a site with node roles, an action that fails or is skipped puts a **⚠** on its node's hub card or repeater tile, for the people who may control that node. Hover it for the time and the reason, or click it to open Schedule with that node picked. Opening Schedule clears it for you; others keep theirs until they open it, and the next failure brings it back. See [Fork features](fork-features.md#failure-flag-for-scheduled-actions).
- Every run is in the [action log](action-log.md), with its result.
