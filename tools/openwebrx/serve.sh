#!/bin/sh
# What the OpenWebRX+ container runs, instead of the image's own start script: that one brings its stock bookmarks and
# settings. The config's folder is otherwise empty, so what the Web SDR sends is only what settings.py wrote.
set -eu
printf '[core]\ndata_directory = /var/lib/openwebrx\ntemporary_directory = /tmp\n[web]\nport = 8073\nipv6 = false\n' \
  > /etc/openwebrx/openwebrx.conf
cp /settings/*.json /var/lib/openwebrx/
codecserver &
exec openwebrx
