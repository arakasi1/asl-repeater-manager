# Architecture: the network map and the map-main page

For agents changing the network map or the map-main page. The rest of the dashboard is in [`architecture.md`](architecture.md).
One fact per line: keep it so, and add a fact under the module that a reader changing that behavior would open.

## Which maps there are

- **Maps with cards** are the Network card's (map on and at least one hub, `hubTabsOn()`, `body.map-main`) and the map-only page's on a site with a hub (`netmapOnlyCards()`). `netmapCardsWire` gives both bodies `map-cards`.
- **The section map** (no cards) is the "Network map" section of a site without hubs, on its map-only page too.
- `map.cards` says whether a map has cards: set once by `netmapCreate`, and `size.cards` in the layout and in what the drawing shares with it. Ask nothing else.
- Wide form: `netmap-layout.js`, plus the lines of `netmap-lines.js` on maps with cards.
- Phone (stacked) form: `netmap-spine.js` on maps with cards, `netmap-phone.js` on the section map.

## Rules across modules

- `tests/test_map_layout.py` lays out every map check state in plain node, with cards and as the section map; there is no page and no stub of one, so whatever the layout or `netmapSizes` reads of a page fails every test there (#328).
- `tools/map-check/rules.js` serves both the map check, on what is drawn, and those tests, on a layout in the same shape (`tests/map_layout/drawing.js`); `tests/map_layout/check.js` names which of its rules a layout is held to, and has the ones for layouts alone.
- `check.js`'s `MORE_STATES` are what the map check has no state for (a repeater's own links, a bridge kept out, one hub's map): only who is where is tested, by `placesOf`.
- Anything new drawn in an item's body must go in its `sign` (`netmapBody`), or it won't redraw.
- Cards, hub boxes, bridge cards, the details box, the talker banner and each crowded box's scrolling element are HTML; the rest of the map is SVG.
- One element per repeater or hub per place: patch them, never rebuild.
- A new mark or state on maps with cards needs an entry in their key (`netmap-key.js`).
- Talking colors are `--talk-fill`, `--talk-edge` and `--talk-ink`, each used with a fallback: fill and edge to `--keyed`, ink on the map's and cards' fill to `--bg-raise`.
- Last heard's talking row falls back differently: its fill to a 16% `--keyed` tint, its edge to `--line`, its ink to `--keyed` (`css/network.css`, `css/heard-panel.css`).

## Server side

- `asl_rm/netmap.py` builds the `netmap` message from the settings, the polled snapshots and the previous message, so `since` and `heard` hold still between polls.
- On a site with roles, a talker whose audio crosses two or more of our nodes on its way in gets `path` (`_stamp_path`): steps of node ids along the drawn audio.
- A talker that is a bridge whose digital talker is known gets `digital` (`current`, from `NetworkTracker.talkers`, #227), which the banner, the hidden talker line and the details box name.
- `asl_rm/netmap_far.py` adds AllStarLink's far branches with `network_map = asl`.
- In demo mode its `fetch` hook is the hub demo's made-up stats (`demo_network.allstar_answer`, from the links up and `BEHIND`) in place of the HTTP request, with `private_below` as the public floor.
- Everything after that answer (budget, limiter, cache) is shared with a live site.
- With a branch closed, it also asks for the first level beyond a node one of our hubs dialed out to, class Linked (`FarRings.hubs`, `_beyond`): at most `MAX_FIRST`, not drawn until its branch opens, due after everything drawn.
- From that level it names the last node to key up on the Linked link (`far_talker`: `id`, `asof`, `count`, `desc`; `Entry.keyed_since`). An answer read over `STALE_SECONDS` ago names nobody, since that level can wait behind a full map.

## `netmap.js`

- What the layout needs of the page reaches it as arguments: `netmapNear` puts `netmapAbout`'s facts on each node (`role`, `call`, `name`, `number`, `tag`, `frequency`, `outOf`), and `netmapSize` gives it `cards`, `crawls` (`network_map = asl`) and `width(font, text)`, a canvas's.
- `netmapSizes` makes the size functions from those three alone, so the tests call it with fixed widths. The drawing has them as `live.size` or `map.size`.
- Draws what the layout returns: one object per map from `netmapCreate()`, plus the shared `netmapState`.
- A map's `hub` reaches the layout as `stage.hub`. Only the map-only page's `hub=` sets it, and with it `hubs()`, the panel of that hub and those joined to it.
- `netmapGroups` takes its hubs from the panel, so there `stage.hub` only leaves out the "Not on a hub" band.
- `netmapDrawCardLine` draws a card's line: `netmapDrawSpineTalker` on a phone with cards, `netmapDrawCardTraffic` on the other maps with HTML cards, `netmapWire` on the section map.
- `netmapAround` runs after each draw of a map: phone class, AllStarLink age line, talker banner and, on maps with cards, the key.

## `netmap-layout.js`

- `netmapLayout` places the wide form's bands without reading the DOM, and hands a narrow stage to `netmapPhoneLayout`.
- `netmapGroups` (who goes in which band) serves both forms.
- On a panel's map `netmapGroups` homes a repeater only in a hub of the panel. Else it goes to the last band, "Not on a hub" (`netmapLooseName`), and its card names the hub it is in that the page leaves out.
- With the panel's `loose` set given, a hub with nothing linked is a band after the linked ones, unless it holds a bridge kept out of it. For hubs `loose` decides only this order; it also names the repeaters "Not on a hub" may have.
- Hubs joined to one hub are below it in the page's order, each with those under it; `netmapUncross` changes their places where brackets would cross, for as few crossings as it finds, on List too (`hubListOrder`), but not on a site without roles.
- It never takes a hub out from under the one it is joined through, so some crossings stay, as with four hubs all joined to each other.
- The gap between two bands is taller where two or more brackets cross it on their way round cards (`netmapBandGap`, by the spacing's `turn`).
- `netmapSlim` gives a hub's box its slim "idle" form: any hub with nothing linked and no card in its band.
- `netmapPlaceBox` places every box of pills; `lined` (wide) and `single` (phone) are its two forms for maps with cards.

## `netmap-lines.js` (traffic lines, spec #286)

`css/netmap-lines.css` styles them; `netmap-spine.js` lays them out on a phone.

- Maps with cards have a listeners' line from a hub out, in `--hear-edge` falling back to `--network` (wire class `hear`), and a talker's line to the hub, never both for one node.
- On those maps `.hears` outlines take the listeners' color (their weights are `css/netmap-talk.css`'s).
- The key has `netmapLineKey`'s Talker's line (`send`: a live join, or a live wire not `hear` with its audio coming in) and Listeners' line.
- The key's The audio's path (`path`) is only for a box's own wire lit out the old way, as a repeater's own links' is.

### A hub's boxes, wide form (#288)

- Boxes of pills (Linked nodes, App users, a Linked out box) are `lined`; a pill alone, a repeater's `own` box and the loose band's boxes are not.
- `netmapHubBand` passes `lined` to `netmapPlaceBox`, which takes the left padding (`lane`), row gap (`rows`), room under the name (`lead`) and foot from `NETMAP_LINE`, puts the pills the hub hears (`sends`) first and marks the box and its pills.
- A lined box has no `line`; its own wire is `none`.
- `netmapGroupLines` cuts the listeners' line, over the pills that aren't talking (not `talks`, which a pill can be without `sends`: on another hub), into items `line hear <box> …`, each with `beyond` for `netmapLineSides`.
- Those items are `out` (from the vertical in the left padding to the hub, level with the first row that has one of the pills), `down i` (that vertical, from there to each lower row), `row i j` and `stub <pill>` (at its pill's spot, so it slides with it).
- `netmapDrawGroupLine` draws them: gray, or lit while someone beyond gets the audio, a lit stub then `pointed` with its `.line-in` arrowhead.
- In a crowded box they are in the crowd's drawing through `put`, each with a `crop`, the heights that must be in view (`netmapRowCut`, class `cut`, #280).
- `out` stays in the map's drawing, where `netmapLinedView` moves it level with the first row wholly in view; `netmapLinedScrolled` updates it and the cuts on each scroll.
- A talker's line there is `netmap-traffic.js`'s, started by `netmapLinedExit`: the first of a row leaves at mid height, each further one through its top, `NETMAP_LINE.over` and then `apart` above the row.
- `netmapLinedRoom` adds room for those where a row has more talkers than the gap always holds.
- In a crowded box, once its pill is out of view, a talker's line starts at the box's edge, `apart` from the others there.
- A branch's line from a pill not last in its row leaves over the row, or under the talkers where a further talker's line is in the way (`netmapLinedBranch`).
- Several such lines share the room over the row; over a box's first row, with more than `NETMAP_BRANCH.few` branches open, they keep `clear` of it.

### Cards and a pill alone (#287)

- Each of a hub's cards has one line straight to it: the card's own `line` from `netmapHubBand`, in the card's item, so it slides with it. A bridge kept out of the hub has none.
- It is one element whose state gives its color and direction (wire classes `card-line`, `hear` while it is a listeners' line, `pointed` while its `.line-in` arrowhead into the card shows).
- It is `pointed` at rest too for a listen-only link whose card listens, and ends `NETMAP_LINE.clear` or more short of the card in every state.
- A pill alone (`dialed`) has the same line from its box's `line` (`netmapDrawDialed`), and none while it talks on another hub only (the box's `unheard`).

### Joins of two hubs (#289)

- A join is in the lower rail's `joins`, drawn in that rail's item by `netmapDrawJoin`, so it slides with it.
- `netmapPlanJoins(net, lines)` marks one between neighboring bands `straight`, and `netmapPlaceStraightJoins` puts it down the middle of the hubs' column.
- A straight join has at least `size.wire` from the upper rail's foot to the lower's head (`netmapLayout`), and is longer where open branches reach below the upper rail.
- Any other join is a bracket from `netmapPlaceJoins`, spaced by `NETMAP_JOIN_LINE` (`NETMAP_JOIN` on the section map).
- On maps with cards both kinds are `lined` (wire class `lined`: thin and gray at rest), with their arrowhead from `netmapDrawJoinWay`.

## `netmap-spine.js` (phone form with cards, #259, #290)

Entered from `netmapPhoneLayout` when `size.cards` is set. `css/netmap-spine.css` styles its arrowheads.

- Each hub's band is one column: its cards, the hub, then the hub's boxes. The talkers' lines run left of it, the listeners' line right of it.
- The joins' lanes are left of the talkers' (room for one always, with two hubs or more). All lanes are spaced by `NETMAP_SPINE`, its `tight` where the column would be under `least`.
- A hub's boxes are `sided`: no line of their own (their wire is `none`), one pill to a row (`netmapPlaceBox` with `single`).
- `netmapSpineBand` leaves what the lines need in `rail.lanes`: `above` and `below` say who has a line to the hub, from the nearest outward, and whether it `sends` or `listens` (neither for a pill talking on another hub only).
- `netmapSpineJoins` adds where the talkers' lines meet the hub's box, `over` and `under` its joins' joints, so none cross.
- The phone plans its joins anew, all in lanes (`netmapPlanJoins` without `lines`); `netmapSpineJoins` places them, `lined`, with their arrowhead in the join's `gap` between two bands.
- `netmapSpineLines` works the lines out from `rail.lanes`.
- The listeners' line is items `line lane <hub> …`: `hub` (from the hub, with the joint), `by <id>` (down the side, from there to the next one in) and `to <id>` (into a card or pill, placed with it so it slides along).
- Those are in `rail.lines` or, over a box's frame, `box.lines`, each with `beyond`, and drawn by `netmapDrawGroupLine`.
- A talker's line is its card's or pill's own `line`, drawn by `netmapDrawSpineTalker` in the card's item or `line <pill>`; it `merges` into the nearer talker's on the same side.
- All of these are in the map's drawing, so `netmapCrowdScrolled` hands a scroll to `netmapSpineScrolled`, which runs `netmapSpineLines` again and draws them.
- A pill not wholly in view has its pieces `cut`, and a talker's out of view starts at the box's edge (`netmapSpineTalker`).
- An open branch is under its pill inside the box (`netmapSpineBranches`), drawn through `put`, so it scrolls with it.
- A repeater's own links keep a box under its card with a line from the card's foot, which carries a talker's audio in too.
- The repeaters in no hub have no lanes: each has its card, then its own links.

## `netmap-phone.js` (section map's phone form, #167)

- A band reads top to bottom: cards, the hub as a bar (`netmapDrawBar`), then its boxes, with the wide form's marks.
- It shares `netmapPlaceJoins`, `netmapWire` and `netmapDrawBox` with the wide form, and reads no DOM.
- `netmapPhoneBelow` (the stage width under which either kind of map stacks), `NETMAP_PHONE` and `netmapPhoneBranches` are here, and maps with cards use them too.
- `netmapPhonePast` takes a talker's line in a box of own links right and past the open branches under it, where the box's line moves over for it. The branches' lines have the box's left padding.

## `netmap-traffic.js`

- `netmapTalkerLines` gives each pill its owner hears (`sends`) a line of its own, beside the box's where that has one.
- Two kinds of pill get none from it: a pill alone, whose box's line carries it (`netmapHubBand`), and a hub's pills on a phone with cards (`netmapSpineLines`).
- On the map it is an item of its own (`line <pill>`), so the box does not clip it.
- While a pill slides to its place, `netmapDrawTalkerLine` redraws its line each frame.
- Meanwhile only the line's start moves: `netmapWire` places the joint by the line's own place, and the last redraw is in that place, with nothing left of the slide (#296).

## `netmap-crowd.js` (crowded boxes, #190)

- A box of pills with more than `NETMAP_CROWD.rows` rows stops growing and scrolls, its pills in an HTML element over its frame. A repeater's own links and every box on the map-only page show whole.
- The layout gets each box's scroll position (`stage.scrolled`) and works out the lines again as it scrolls.
- `netmapCrowdTalkers` has the starts of all its talkers' lines at once: one whose pill is out of sight, or whose line has no room left beside its row, starts at the box's edge, `NETMAP_CROWD.apart` from the others there. A `lined` box has `netmapLinedExit` for it.
- A key-up scrolls its box to the talker (`netmapCrowdFollow`).
- The scrolling element is never moved in the DOM once inserted, as that would scroll it to its top.

## `netmap-cards.js` (HTML cards over the map, #209)

`css/netmap-cards.css` styles the layer and the page's columns.

- Owns the layer of HTML cards and hub boxes over the SVG, at the layout's places: placing, measuring hidden samples per form, Tab order (`netmapTabStep`) and `pageColumns()`.
- A repeater card's measured height changes with the labels, the form, the note line, the Unanswered figure and the schedule line's words, never with a key-up; `netmapCardCheck` draws the map again when its shape changes.
- Hub boxes have `hubBoxShape` and `netmapHubBoxCheck` for this (`hub-box.js`), bridge cards `bridgeCardShape` and `bridgeCardCheck` (`bridge-card.js`).
- A font that arrives, a theme or Touch clears every measured size (`netmapCardsWire`).
- A repeater's card under `NETMAP_SNUG` wide in the phone form has `data-snug` (`netmapCardSnug`, #290): its number moves into the meter's row, on its sample too.
- Each band starts with a visually hidden heading naming its hub (`netmapOverlayHeads`), not a Tab stop.
- The line between columns is `NETMAP_HTML_WIRE`, 64 px (#257), which `netmapCardSizes` gives the layout as `size.wire` in `NETMAP_WIRE`'s place; the section map keeps `NETMAP_WIRE`.
- `netmapPhoneBelow`, `PAGE_COLUMNS_AT` and the breakpoints in `netmap-cards.css` follow `NETMAP_HTML_WIRE` (the CSS by hand).

## `netmap-dialed.js` (the node a hub dialed out to, #256)

- On maps with cards, a hub's links of class Linked go first right of its rail (`netmapHubKinds`, `netmapPlaceHubBox`); app users are not among them, and a link still connecting has no class yet.
- One alone is a box of kind `dialed` holding just that pill, `alone`, with no plate or name and the pill's own line (`netmapBoxWire`, `netmapDrawDialed`). Two or more are a **Linked out** box.
- Repeaters' own boxes and the section map don't use this.
- It also draws the newer marks for maps with cards: ↗, headphones and the smaller `app` (`css/netmap-dialed.css`).

## `netmap-via.js` (who is keyed beyond a Linked link, #254)

- On maps with cards, draws the link's `far_talker` as a second line on the pill: "via <node> <call> · delayed".
- The pill alone (`netmapPlaceDialed`) and every row of a box holding one (`netmapPlaceVia`, the phone's boxes too) are `NETMAP_VIA.height` taller, and the pill's spot has `via`.

## `netmap-far.js` (AllStarLink's branches, #166)

- A "+N" opens its node's branch through the socket's `netmap-more` action; the server keeps which are open, for every page.
- A branch goes beside what it hangs from where it fits the map's width, else on a new row below; on a phone, under what it hangs from.
- Far nodes are never live: no talker, no audio; one its stats show keyed has a dotted ring.
- With more than `NETMAP_BRANCH.few` branches open, their lines to rows below stay `edge` from the map's edge (`netmapBranchesSpread`): closer together and, beside full boxes, with up to `spare` of those boxes' right padding. No pill moves.
- With fewer, or on a site without roles, the lines are only squeezed into the map's padding (`netmapBranchesDown`), and can come 3 px from the edge.
- On maps with cards a pill's "+N" sits in room kept right of it, outside its plate, where its branch's line leaves (`netmapMoreApart`, `netmapMoreSpot`, `netmapMorePlate`, #255). A far node's stays inside.
- The layout puts that room on each pill (`netmapMoreRooms`): `chipRoom`, and `moreRoom`, what its words leave free for any "+N".
- `netmapFarLine` shows the stats' age, and leaves the key of a map with cards alone.

## `netmap-chips.js` (branches as chips on maps with cards, #258)

`css/netmap-chips.css` styles them. The section map keeps the "+N" and nested boxes.

- A pill's "+N" is a chip, "+22 · 1 keyed", in that room (`netmapChipRooms`, as `size.chip`: `narrow` in a box, `wide` beside the pill alone), as tall as the pill's words (`netmapChipRow`, also where its line leaves).
- The keyed count beyond a hub's Linked node is the link's `far_talker.count`, open or closed (`netmapChipCounted`), so the chip, the branch name and the via line agree.
- Elsewhere the count is the far nodes' flags while the branch is open.
- A count shows only above 0: always on the open branch box's name (`box.keyed`), and on the chip where it fits.
- A branch opened inside a branch is a list in its parent's box (`netmapChipRows`, `box.lists`, `netmapChipLists`), never a box: `netmapChipOpeners` gives far nodes no places of their own and `netmapPhoneBranches` doesn't recurse there.
- On a phone a branch in a hub's box is under its pill (`netmapSpineBranches`), and one in a repeater's own links is under their box, on `netmapChipPhoneLine`'s line.
- The far node a `far_talker` names gets the class `far-talker`.

## `netmap-timer.js`

- The talker's timer (`tx` on a node) on a card, rail or pill and in the section map's On the air line; `talkTick()` (`talk-time.js`) counts it. It only counts up.
- The time-out warning (`tot` on a node of ours, `.netmap-tot`, #377) is on that node's card, whoever talks; `netmapTimed` makes it of the message's `timeout`, `tx_since`, `timed_out` and `unread`.
- `netmapTotTick()` counts it from `talkTick()`, which runs on with no talker's timer on the page while a warning's count is there.
- Its mark is there, empty, for the whole count. On an SVG item it comes first in the body and covers the parts marked `tot-under` while it shows; on an HTML card it is made and removed by `netmapTotCard`, in a repeater's meter row, whose height is fixed, or after a bridge's number.
- The count is the server's (`asl_rm/timeout_count.py`: the rules; `asl_rm/timeout_watch.py`: the engine's side, and when `NodeStat` is asked). A hub has none.
- On maps with cards it is plain text on the talker's fill (`netmapTxMark`, `netmapTxWidth`, #255).

## `netmap-banner.js` (phone talker banner, #260)

`netmapBanner`, from `netmapAround`, on maps with cards in their phone form. `css/netmap-banner.css` styles it.

- It is first in the stage, sticky and taking no room, over an empty strip that `netmapSpineLayout` keeps above the first card (`netmapBannerStrip()`: `NETMAP_BANNER.strip`, plus `far` for a second line with `network_map = asl`, #282).
- It shows the first talker, then "+N" for the others.
- Its time is a `netmapTxLine`, so `talkTick` counts it. Its way in is the talker's `path`, and a link's `far_talker` is in `netmap-via.js`'s words.
- It reads out only talkers that have a way in or a far talker: who keys up is already read out (`sayHubAir`; the map-only page's hidden On the air line).

## `netmap-details.js`

- One details box, at the end of the body, serves every map, and is about one link.
- Its wording comes from `hubRowWho` and `hubRowTimes` (`network.js`), which the list rows use too.

## `netmap-key.js` (key of maps with cards, #261)

- The key is built once by `netmapKey(true)`, each entry tagged with the state it shows (`data-shows`), behind a **Key** button (`netmapKeyFits`).
- After each draw `netmapKeyShown` hides the entries whose selector in `NETMAP_KEY_SHOWS` matches nothing in the stage, so the key follows the classes the draw gave.
- The key keeps the tallest it has been at that width, with room for a key-up's entries (`NETMAP_KEY_TALK`), so a key-up moves nothing under it.

## `netmap-watch.js`

- Tracks which maps are on screen and tells the server, with 30 seconds of grace (`NETMAP_LINGER`) after the last scrolls off.
- A hidden tab stops counting at once.

## `netmap-only.js`

- `/?view=map` shows the map alone, with optional `hub=` and `hide=`; loaded in the head.
- It writes no stored choice, and its cards and hub boxes have no buttons.

## `hub-tabs.js`: the Network card (#271, #272, #273)

- Builds one card, `#network-map`, before `#hub-cards`, with the List and Map tabs and one map (`hub: ""`). The Network map section exists only on a site without hubs or on the map-only page.
- The map's `hubs()` gives every hub the node choice keeps, in config order, their counted joins, and `loose`, the repeaters and bridges the node choice keeps (`hubNetworkPanelOf`).
- The map-only page without `hub=` draws the same panel (`hubNetworkPanel`).
- One Map/List choice, saved as `asl-rm-network-tab`; `networkTabSaved` reads the old per-hub `asl-rm-hub-list` once (any hub on List: List), then drops it.
- The filters and **Pop out** are in the card's header before the tabs, grouped at the right (`hubMapTools`, `.hub-head-end`; tabs on top where they wrap). The footer holds only the key.
- Off the Map tab the buttons are out of sight but keep their room (`.off`), so the tabs don't move, except on a phone.
- Every hub card stays hidden in `#hub-cards`. Its List part (`hubTabs`: box, repeaters' row, table, or `.hub-list-none` in place of an empty one) is built with its first snapshot, linked or not, and lives in the Network card's List.
- `paintNetworkList` keeps those parts in the map's order, moving only the ones out of place, then `#network-loose`, "Not on a hub".
- The order (`hubListOrder`) is `netmapPanelOrder` over the counted joins from the snapshots, since the map's message stops on List, then the idle hubs.

## Other modules of the map-main page

- `repeater-card.js` is the one builder and painter of a repeater's card wherever it shows (`where`: `strip`, `map`, `list`, `alone`).
- `repeater-sections.js` holds List's card rows (each hub's, and "Not on a hub") and which repeaters are in no hub on the page (`repeaterStandalone`, `standaloneShows`).
- `paintStandalone` fills `#network-loose` with `alone` cards (note: `standaloneNote`).
- `hub-box.js` is the one builder of a hub's box (map, List) and of where its questions go (`hubAskSlot`). Its `hubPickSlot` places the question of every pick, map or not: on the card or box the picker was opened from while that is on the screen, else in the hub's box.
- A hub's ⋯, or its card's More with the map off, has Unlink from … (`unlinkItems` in `verbs.js`, #359), made on the click that opens the menu from `state.nodes` (`unlinkable`), other hubs' own links included, as one that is still connecting or being redialed shows only at the end that dialed; it is the ✕'s `remove`.
- On a map an idle hub's box is slim (`hubBoxForm` "idle", #272). The box's glyph and heavier, rounder frame (`HUB_BOX_ROUND`, which the SVG ring under it follows) are #257's.
- `hub-link-ours.js` gives a hub Link to… in place of Add (#270), Our nodes first. One of ours, picked or typed, is sent as the server's Add with `say_who_calls`, so its question says which node calls into which. Without `say_who_calls`, Add's question is unchanged.
- `bridge-card.js` is the one builder and painter of a bridge's card (map, List, `alone`, strip). It is never an `.rcard`, so nothing of a repeater's paints it, and the layout places it as a card after the repeaters.
- A bridge's ⋯ has Link to… and Disconnect (`fillBridgeMenu`, #316), then Scheduled links… (#320), before DVSwitch…, and its header a ⚠ (`scheduleFlag`). Its question shows in the card's `.tile-actions`, which on the map hangs under the card as a repeater's does, so the card keeps its size.
- What a bridge carries (`bridgeAbout`, #285) comes from `nodes.ini` through the startup data, is built in once, and is not in the strip.
- A bridge the dashboard keeps out of its hub (#230) stays in that hub's band, List row and strip note (`bridgeOutOf`); `onBridgeNetwork` redraws the maps as that changes.
- One kept in for an outside link (#317) is drawn as any bridge in its hub; only its card's line says so (`bridgeKeptText`), in the element that says why one is out, so `bridgeCardShape` counts it the same way.
- A bridge's talkgroup line has a fixed height. It comes from the socket's `bridge_tunes` (`bridge_tunes.py`: sent on change each poll cycle and after a retune, cut by `limited_view`).
- That line's RX lamp follows `network_view`'s `on_air`, and the bridge's own receiver on a page that follows it.
- `hub-schedule.js` paints each hub box's schedule line, On now or Up next, from the socket's `hub_schedule`, in place of the hub card's "Next:" line.
- `hub_schedule.py` makes that message, cut by `limited_view.public_hub_schedule`: on now from the runs, the week's starts from `ScheduledLink.starts` by `next_on_hubs`'s rule.
- A run whose node is off its target is left out of that message (#363): `ScheduledLinkRunner.look_for_moved` reads the links of each run on every engine tick, apart from the runner's own `tick`, and once as the engine starts, before pages are told anything; `has_moved` says what it last saw. It is kept in memory only. The rule is `is_off`; when nobody can tell, what was seen last stands.
- Each start carries the server's day heading, so the message changes, and goes out again, as the day turns.
- The box's line is in its redraw signature (`hubBoxShape`, with its name, which wraps to three lines, #283).
- The line opens the hub's 7-day agenda (#269): one lazily built `<dialog>` adopted by `popups.js`, a bottom sheet on a phone.
- The agenda's On now row has End now (#361), which ends every run of the shown name on the hub (`hub_schedule.behind_on_now`). Whether to offer it isn't in `hub_schedule`, which visitors get: `askHubAgendaEnd` asks `/api/scheduled-links/on-now/{hub}`, for operators only, on open and after each `hub_schedule` and `link_ends` message. Ending first looks again at the runs that `has_moved` (`look_again`), as that can be a tick old.
- Beside it, Change end… (#367) posts to `…/on-now/{hub}/change-end`, about the same runs (`_all_to_end`). The answer to an empty request is what the form is to say, with `shown` (each run and its end), which goes back with the pick: when that is no longer so, nothing changes and the page asks again. Checked once more with the runs reserved, and then all are saved or none.
- That row and the place of its question or form are kept elements outside the part built again (`.hub-agenda-week`), so a message takes the focus from neither.
- The agenda is placed under its line on open, on scroll and resize, and after its box is painted or slides (at most once a frame then, with no frame loop).
- `hub-schedule.js` also paints each repeater card's line from the message's `nodes` (#284): by the node a link moves, never a hub (`hub_schedule.lines_of`), cut by `limited_view.public_node_schedule`, which names a hub of ours and never an outside node.
- A card line's words wrap, so they are in the card's redraw signature (`netmapCardShape`) and painted on its sample. It opens the target hub's agenda.
- `hub-panels.js` says which hubs are joined: once established, until 5 s after a drop (`hubPanels.counted`). A map holds the join meanwhile (`hubPanelData`), and the map-only page's `hub=` groups by it.
- `hubParts(card)` finds a hub card's "Next:" line and table wherever they moved.
- `stats-fold.js` is the arrows that fold stats on phones; `node-choice.js` moves the node buttons into Settings.
- `talk-time.js` is the one timer for Last heard and the map (`talkTick()`).
- `heard-panel.js` is Last heard's scrolling frame and its Hide tab.
- `heard-filter.js` filters Last heard by hub or repeaters: it sets which nodes `/api/heard` is asked for (`origin=yes` for repeaters) and which socket rows are kept. `state.heardLive` stays whole.

## Which sites

- With the map off, or without roles, a site keeps the old strip and cards.
- Last heard's frame and filter go by roles alone (`state.boot.network`), so a site with roles has them with the map off too.
- The full table is "Which sites" in spec #203 (GitHub issue).
