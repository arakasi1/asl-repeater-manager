# Web SDR

A Web SDR is a receiver on the internet that people listen to in a browser. You can name one here, your own or someone else's, as long as it runs OpenWebRX or OpenWebRX+, 1.2.0 or later. The dashboard then shows its live waterfall, with your repeaters marked on it. There is no sound yet.

## The dock

On a desktop or tablet, the **Web SDR dock** opens by itself along the bottom of the dashboard:

- **The name and the band:** the band's name as the Web SDR gives it, beside the range it really shows. Both follow when somebody changes the band there.
- **Your repeaters** at their frequencies, each with a line down to its signal. Two on one frequency share a mark. Any outside the band are listed after **Not in this band**. Every node with a [`frequency`](configuration.md#node-roles-labels-and-operators) counts, partners' included.
- **The waterfall:** the newest line is on top, and the stronger a signal the brighter it is.
- **Taller** makes it just over half the window, and **Hide** leaves a small **▴ Web SDR** tab at the bottom left. Each browser remembers both. Where the system asks for reduced motion it starts hidden.

It is connected only while it is open, and takes one of the Web SDR's places for that time. Hiding it disconnects at once. If the connection ends, the last picture stays until you hide the dock and show it again. A Web SDR older than 1.2.0 is disconnected as soon as it has said its version.

The dashboard never changes the band, which would change it for everyone else there. The dock isn't on the Admin, History and Stats pages, the pop-out map, or a phone (a window up to 640 px wide or 480 px high).

## Setting it up

In `asl-rm.ini`, then restart the dashboard:

```ini
[web_sdr]
url = https://sdr.example
```

**Ask the owner first if it isn't yours.** Each viewer's browser connects to it by itself, never through the dashboard, so the owner sees the address of everyone who does.

| Key | Values | Meaning |
| --- | --- | --- |
| `url` | `http://` or `https://`, a host, and if needed a port and a path, e.g. `http://sdr.example:8073/radio` | The Web SDR's address. Anything from a `?` or `#` on is dropped. Without it the feature is off. `demo` is the [made-up Web SDR](development.md#the-made-up-web-sdr) of demo mode, and works only there |
| `name` | text | What to call it, in place of the name it gives itself |
| `access` | `everyone` (default) or `login` | Who gets it: everyone who may watch the network, or only people who are logged in. Anything else counts as `login`, with a warning |

### Several dashboards at one address

OpenWebRX+ takes many connections at almost the same moment for a robot. About five from one address within a few seconds ban that address for 12 hours. A browser that restores a window full of dashboard tabs can do that, and so can several people in one building who open the dashboard together. Connections 2 seconds or more apart are safe.

The Web SDR's owner can turn this off in its general settings: **Detect and ban bots trying to connect** (`bot_ban_enabled`), which is on by default. It is on or off only, and turning it off also stops it from banning people who keep switching its bands. If the Web SDR isn't yours, that is its owner's to decide.

## When something is wrong

A mistake never stops the dashboard from starting. It is logged as a warning, and admins read it on the Admin page's **Web SDR** tab, which is there whenever `url` has anything in it. Nobody else is told.

- **A bad address** turns the Web SDR off. That is one with no `http://` or `https://`, no host, an impossible port, characters that don't belong in an address, or a username or password in it. What you typed isn't repeated, in case it holds a password.
- **An IPv6 address** by its number is a bad one too, since browsers don't let a page connect to it. Use a host name. Write a host with letters beyond a to z in its `xn--` form.
- **A `frequency` with no number in MHz**: a node is placed on the Web SDR by the first decimal number in its [`frequency`](configuration.md#node-roles-labels-and-operators), such as the 146.940 of "146.940 MHz". Write a whole number with its decimals, `147.000`. A node with a `frequency` that has none gets no place.

## Who gets the address

The server decides, for the address, the name and everything else about it at once:

| | Not logged in: `public = none` | `read` or `limited` | Logged in, any role |
|---|---|---|---|
| `access = everyone` | ✗ | ✓ | ✓ |
| `access = login` | ✗ | ✗ | ✓ |

- **The page's security policy** keeps a browser from connecting anywhere but the dashboard. It opens for this one address, scheme and port included, and only for people who may have it. After logging in, the page has to load again for that.
- **`login` hides the address on the dashboard only.** It doesn't protect the Web SDR, which anyone who knows its address can still open.
- **With `everyone`**, any visitor's browser can read the address.
