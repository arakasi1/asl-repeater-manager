# Install on a node

You need an AllStarLink 3 node on Debian 12 or 13. Download the `.deb` for your version from the [latest release](https://github.com/arakasi1/asl-repeater-manager/releases/latest), then install it from the folder it is in:

```bash
# Debian 12 (Bookworm):
sudo apt install ./asl-repeater-manager_*.deb12_all.deb

# Debian 13 (Trixie):
sudo apt install ./asl-repeater-manager_*.deb13_all.deb
```

Then open `http://<node>/asl-rm/`. On an ASL3 appliance, port 80 forwards to HTTPS, so you land on `https://<node>/asl-rm/`. The first visit asks you to create the admin account. That needs the one-time setup code the install prints, which is also in `/var/lib/asl-rm/setup-code` (`sudo cat` it), so nobody else who reaches the page first can claim the node.

The package:

1. pulls in `python3-aiohttp`, `apache2`, and `sudo`, and `python3-maxminddb` (recommended; the optional ISP lookup needs it)
2. creates the `asl-rm` system account the dashboard runs as
3. reads the node numbers and callsign from `/etc/asterisk/rpt.conf` and the AMI login from `/etc/asterisk/manager.conf`, and writes `/etc/asl-rm/asl-rm.ini` and `nodes.ini` (readable only by root and the `asl-rm` group; the AMI password is never printed)
4. copies an existing Supermon `favorites.ini` into `/etc/asl-rm` when it finds one, so removing Supermon later leaves your favorites in place
5. starts the `asl-rm` service on `127.0.0.1:8420` and publishes it through Apache at `/asl-rm/` on ports 80 and 443
6. turns on the admin tools through `/usr/lib/asl-rm/asl-rm-admin` and its sudoers rule (set `[admin] enabled = no` to turn them off; see [Admin tools](admin.md))
7. writes `/etc/asl-rm/node_info.ini` (copied from supermon-ng when it is there) and starts `asl-rm-node-status.timer`, which fills in the [node status block](node-status.md)
8. installs `asl-rm-isp-update.timer` turned **off**: it downloads the database that gives [connection history](connection-history.md#isp) sessions their ISP, and fetches from the internet only once you enable it

**Updating**: download the newer release and install it the same way. There is no apt repository, so `apt upgrade` doesn't update it. Your config, users, and history are kept and the service restarts on the new version.

**Removing**: `sudo apt remove asl-repeater-manager` keeps `/etc/asl-rm` and `/var/lib/asl-rm`; `sudo apt purge asl-repeater-manager` deletes them too, along with the admin edit history in `/var/backups/asl-rm`.

| Path | What |
| --- | --- |
| `/etc/asl-rm/` | `asl-rm.ini`, `nodes.ini`, `dvswitch.ini`, favorites, command templates |
| `/var/lib/asl-rm/` | users, sessions, last heard, node directory cache |
| `/usr/share/asl-rm/` | the program and the example config files |
| `/etc/apache2/conf-available/asl-rm.conf` | the `/asl-rm/` proxy |

Logs: `journalctl -u asl-rm`.

## HTTPS

`deploy/apache-asl-rm.conf` proxies `/asl-rm/` to the dashboard on `127.0.0.1`, including the websocket. It works inside the existing ASL3 Apache site, so it shares that site's certificate. The stock certificate is self-signed, so browsers warn once. With a real hostname, `certbot --apache` replaces it.

Over HTTPS the session cookie is `__Secure-asl-rm` (Secure, HttpOnly). Desktop notifications for keyup alerts need HTTPS.

The dashboard trusts `X-Forwarded-For` and `X-Forwarded-Proto` only from the addresses in `[server] trusted_proxies` (default `127.0.0.1, ::1`).
