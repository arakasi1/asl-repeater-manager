# Web SDR

A Web SDR is a receiver on the internet that people listen to in a browser. You can name one here, your own or someone else's, as long as it runs OpenWebRX or OpenWebRX+. So far the dashboard checks the address and hands it to the browsers that may have it. Nothing shows on the dashboard itself yet.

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
