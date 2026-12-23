# Themes

**Settings**, then **Theme** lists the built-in themes (dark, light, blue, green, seafoam, neon purple, and daylight) with a small preview of each. A pick is kept in that browser only, so a kiosk screen and a phone can each have their own.

The stock **Dark** theme is near-neutral graphite with a pale steel accent, so color is left for status: amber means on the air (a local transmitter, a keyed connection, a live Last heard row, a hub's "On the air" line), and the other status colors are calmer. Telemetry and playback share one color, favorite activity is magenta so it isn't mistaken for an error, and warnings (a hot machine, a loud receiver) have their own yellow. Every built-in theme meets WCAG AA contrast for its text, status colors included, which the tests check, as they do that no two status colors are close: local (and transmitting), network, telemetry (and playback), connected, favorite activity, errors and warnings are each at least 12 apart from one another, measured as distance in the OKLab color space times 100.

Each of the others commits to one look:

- **Light** uses GitHub Primer's published light colors: white panels on a pale gray page, Primer's text, border and blue accent colors, and status colors from Primer's color scales (dark brick red on the air, deep cyan for network).
- **Daylight** is for a phone in direct sun: black on white, firm borders, every status color at 7:1 contrast or better, dark amber-brown on the air (a local transmitter, a keyed connection, a live Last heard row), and cobalt for network.
- **Blue** is a night console in deep navy with ice-blue buttons.
- **Green** is a phosphor terminal: green-black, pale phosphor text, amber on the air.
- **Seafoam** is coastal light: sea-glass mist, white panels, deep sea-green buttons.
- **Neon purple** is synthwave: violet-black, cyan buttons, sunset orange on the air, hot pink for favorites.

The stock theme is still dark; an admin can make any of these the site default (below).

**New custom theme** starts from the theme in use, has an optional **Font** (a font family name, such as `Club Sans`; blank keeps the stock font), and opens a color picker for the page colors (background, panels, borders, text, buttons) and the status colors (local, network, telemetry, playback, connected, transmitting, favorite activity, idle, errors, warnings). On a site with node roles it also has **Link classes**: the colors of the Club, Member, Partner, Linked and Visitor tags ([color with meaning](fork-features.md#color-with-meaning-on-tags-and-rows)). A custom theme saved before **Warnings** or the link class colors existed gets the stock ones, or darker ones on a light background. **Transmitting** is the keyed connection row on a node card and the live last-heard row, so you can make the talking node stand out. The page changes as you pick, and a note appears when text would be hard to read. Custom themes have **Edit**, **Export**, and **Delete** buttons. Export saves a small `.json` file that anyone can bring into their own browser with **Import a theme file**.

## The site default

What changes the site for everyone is on the [Admin page](admin.md), under **Site**; Settings changes only your own browser, an admin's too. There, **Default theme** sets what every browser shows that has not picked a theme, including people who are not logged in: pick a built-in theme, one of the site's themes or one of this browser's own custom themes, then **Make it the default**. **Dark (the stock theme)** goes back to the stock look. The site default is kept in `asl-rm.db`, so it is part of the users group in a [settings backup](backup.md).

Changing the site default leaves every browser that has picked a theme on its pick. **Reset everyone to the site default** puts those back too. It asks first, naming the site default. Your own browser changes right away, and every other browser, logged in or not, drops its pick the next time it loads the page. That happens once per reset: a theme picked after that stays. Custom themes made in a browser stay in its list, and so do the site's themes. The reset is in the [action log](action-log.md).

## Site themes

A site keeps its own list of custom themes beside the default, so a custom theme isn't lost when another theme becomes the default. For every visitor, **Settings**, then **Theme**, lists the site's themes after the built-in ones, including for people who are not logged in, and anyone can pick one in their own browser. A pick follows the theme when an admin renames it; if an admin removes it, that browser goes back to the site default.

Admins add, rename and remove them on the Admin page, under **Site**, then **Site themes**:

- **In this browser only** lists your browser's own custom themes that the site doesn't have, each with **Add to site**, which copies it to the site.
- **Import a theme file to the site** adds an exported `.json` theme file without keeping a copy in your browser.
- **Rename** and **Remove** are on each site theme in the list, which also marks the default.
- **Make it the default** with one of your browser's custom themes adds it to the site's themes too, so the site default is always a built-in theme or one of the site's themes.
- Making another theme the default, a built-in one included, leaves the list alone.
- Removing the theme that is the site default asks first, then makes the stock dark theme the default again.

A site keeps at most 20 themes. On an upgraded site, a custom theme that was the site default becomes the first of the site's themes, and so does a default written straight into `asl-rm.db` on the server. If the list is already full when a default is written that way, it stays the default but isn't listed, and the default can't be changed until you remove a theme to make room, so it is never lost. A list written into `asl-rm.db` by hand with more than 20 themes shows only its first 20, and the next change from the page keeps only those. The list is kept in `asl-rm.db` with the default, so a settings backup carries it. To change a site theme's colors, edit a copy in your browser (**New custom theme** starts from the theme in use), add it to the site, and remove the old one.

## Site logo

An admin can put the site's own logo in the header, left of the on-air dot and the site name, on every theme. Everyone sees it, including people who are not logged in under any `public` value, and on the login screen. With no logo the header is the stock one.

On the Admin page, under **Site**, **Site logo** has **Upload a logo**, then **Replace the logo** and **Remove the logo** with a preview. Remove asks first. Other people see a change on their next page load.

- **Files:** PNG, JPEG or WebP, at most 1 MB. The server looks at the file's content, not its name, and refuses one that only starts like an image or is cut short. The page also refuses an image the browser can't open, such as a damaged one. SVG is refused, since it can carry scripts.
- **Size:** 56 px high, 36 px on a phone (640 px and narrower). It keeps its proportions, and one wider than four times its height is shown smaller. Where the logo, the name and the header buttons don't fit side by side, the buttons move below. In a desktop window (wider than 980 px) a wide logo gets smaller before it moves them, so it can be smaller there than in a narrower window.
- **Choosing one:** a clear background, and colors that read on both light and dark, suit every theme.

The browser tab icon and the touch icon stay ASL Repeater Manager's. The logo is kept in `asl-rm.db`, so a [settings backup](backup.md) carries it, and each change is in the [action log](action-log.md).

## Site stylesheet and fonts

A site can add its own CSS without changing ASL Repeater Manager's files: put it in `/etc/asl-rm/custom.css` (or set `stylesheet` in the `[site]` section of `asl-rm.ini` to another path; relative paths are beside `asl-rm.ini`). When the file exists, the page loads it after its own CSS, so its rules win; with no file the page is unchanged. Changes show on the next page load; no restart is needed.

Font files go in a `fonts` folder beside the stylesheet (`/etc/asl-rm/fonts/`). The page serves `.woff2`, `.woff`, `.ttf` and `.otf` files from there and nothing else. Point an `@font-face` at them with a relative URL, then name the family in a custom theme's **Font**:

```css
@font-face {
  font-family: "Club Sans";
  src: url("fonts/club-sans.woff2") format("woff2");
  font-display: swap;
}
```

The page marks the theme in use with its name, so the stylesheet can dress one theme without touching the others: `<html data-theme-label="...">` holds the theme's name in lower case with each run of other characters as a hyphen (a custom theme named `Club Night` gives `club-night`; the built-in Neon purple gives `neon-purple`). A theme picked as the site default keeps its own name. While a theme is open in the editor the page has no label, so those rules switch off until it is saved.

```css
:root[data-theme-label="club-night"] .top {
  background: #1d3557;
  --text: #ffffff;  /* theme colors can be set again inside the header */
}
```

The stylesheet and fonts come from the dashboard's own address, with its usual security headers. The page's content security policy blocks anything from another site, so `@import` of remote CSS, web fonts from a font service, and remote images in the stylesheet do not load: copy what you need into `/etc/asl-rm/`. A theme's font that the stylesheet doesn't supply falls back to the stock font, or to the same font if the browser's computer happens to have it installed.

### A talking color

**Transmitting** is a text color too, so on a light theme it has to be dark, and a talker on the [network map](fork-features.md#network-map) is filled with that dark color. The stylesheet can give "someone is talking" a brighter color of its own, with these variables, and the audio going out to listeners a color of its own:

| Variable | What it colors | When it isn't set |
| --- | --- | --- |
| `--talk-fill` | The fill: a talker on the map, the top of a talking repeater's [full card](fork-features.md#network-map-full-repeater-cards), the pale line under the moving dashes, and Last heard's **Now** row | **Transmitting** (the **Now** row keeps its faint tint of it) |
| `--talk-ink` | The words, icons and tag outlines on that fill | On the map the panels' color, in the **Now** row **Transmitting** (its tags keep their own colors) |
| `--talk-edge` | The outlines and lines: round a talker, the dashes of a talker's line, and the line under the **Now** row. On the map of a site without hubs also round what gets the audio | **Transmitting** (the line under the **Now** row stays the color of **Borders**) |
| `--hear-edge` | On the map of a site with hubs, the [listeners' lines](fork-features.md#network-map-lines-for-linked-nodes-and-app-users): the audio going out from a hub, and the outline of what gets it | **Network** |

```css
:root[data-theme-label="light"] {
  --talk-fill: #ffc043;
  --talk-ink: #241a05;
  --talk-edge: #9a5f00;
}
```

Set the three `--talk-` variables together, on `:root`, for one theme or for all of them. The map's key and the **?** explainer follow. What you set isn't checked: for text that reads, give the ink at least 4.5:1 contrast on the fill, and the edge at least 3:1 on the page background and on panels, since it has to show where there is no fill; `--hear-edge` needs the same 3:1, and should look unlike the edge. A bright fill can't be its own edge on a light theme, but it can on a dark one. Words beside the map and the rows in a hub's list stay in **Transmitting**. The **Now** row takes the color only on a site with [node roles](configuration.md#node-roles-labels-and-operators).
