#!/usr/bin/env bash
# A real OpenWebRX+ in Docker with two made-up radios, for trying the Web SDR's protocol by hand. No radio hardware, and
# no internet once the image is here. It isn't part of the tests or the package.
#
#   tools/openwebrx.sh start PORT [--set KEY=VALUE]... [--for HOURS]
#   tools/openwebrx.sh ask PORT [QUESTION]...      # puts the questions in tools/openwebrx/ask.py to it; --list names them
#   tools/openwebrx.sh capture PORT                # writes tests/web_sdr/ again, starting it itself
#   tools/openwebrx.sh logs
#   tools/openwebrx.sh stop
#
# It listens on http://127.0.0.1:PORT/. --set changes one of OpenWebRX's settings (fft_size=8192, fft_compression=none,
# max_clients=2). It stops by itself after 4 hours, or after --for HOURS. Only one runs at a time.
#
# Its files are under $ASL_RM_OPENWEBRX_STATE (default /tmp) while it runs. The radios, their bands and their signals are in tools/openwebrx/bands.py. Needs docker, and python3 with numpy and
# aiohttp. The image is OpenWebRX+'s, AGPL: it is run here, and none of its code is in this repo.
set -euo pipefail

TOOLS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/openwebrx"
STATE="${ASL_RM_OPENWEBRX_STATE:-${TMPDIR:-/tmp}}/asl-rm-openwebrx"  # deleted by stop
# 1.2.135, built 2026-12-30. By digest, since the tags are pushed again under the same name.
IMAGE="slechev/openwebrxplus-softmbe@sha256:fa651a4818154816f3ff541fa4707551e5c0f226ab737f524ba2a3b1ade67077"
NAME="asl-rm-openwebrx"
SIGNALS="$NAME-signals"

export PYTHONDONTWRITEBYTECODE=1

usage() {
  sed -n '5,9p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2
  exit 2
}

refuse() {
  echo "openwebrx: $1" >&2
  exit 2
}

stop() {
  docker rm --force --volumes "$NAME" "$SIGNALS" > /dev/null 2>&1 || true
  docker network rm "$NAME" > /dev/null 2>&1 || true
  rm -rf "$STATE"
}

start() {
  [[ "${1:-}" =~ ^[0-9]+$ ]] || usage
  local port="$1" hours=4 changes=() seconds
  shift
  while [[ $# -gt 0 ]]; do
    [[ $# -ge 2 ]] || usage
    case "$1" in
      --set) [[ "$2" == [a-z]*=* ]] || usage; changes+=("$2") ;;
      --for) hours="$2" ;;
      *) usage ;;
    esac
    shift 2
  done
  [[ "$hours" =~ ^([0-9]+\.?[0-9]*|\.[0-9]+)$ ]] || refuse "--for takes a number of hours"
  seconds="$(LC_ALL=C awk -v hours="$hours" 'BEGIN { printf "%d", hours * 3600 }')"
  [[ "$seconds" -gt 0 ]] || refuse "--for takes a time above 0: it always stops by itself"
  [[ -z "$(docker ps --quiet --filter "name=^$NAME\$")" ]] || refuse "already running; stop it first"
  python3 -c 'import aiohttp, numpy' 2> /dev/null || refuse "needs python3-numpy and python3-aiohttp"

  stop  # what one that ended by itself left behind
  trap stop EXIT
  trap 'exit 1' INT TERM
  mkdir -p "$STATE"/{samples,settings}
  docker image inspect "$IMAGE" > /dev/null 2>&1 || docker pull "$IMAGE"
  echo "making the signals"
  m17_call > "$STATE/m17.s16"
  python3 "$TOOLS/samples.py" "$STATE/samples" --m17 "$STATE/m17.s16"
  python3 "$TOOLS/settings.py" "$STATE/settings" "$SIGNALS" "${changes[@]}"
  chmod -R a+rX "$STATE"

  # A network of its own without address translation: the port is reachable from this machine, and the containers can't
  # reach anything but each other.
  docker network create --opt com.docker.network.bridge.enable_ip_masquerade=false "$NAME" > /dev/null
  local limits=(--detach --rm --init --network "$NAME" --cap-drop ALL --security-opt no-new-privileges
    --log-opt max-size=5m --no-healthcheck)
  # timeout ends each container's only program, by force if it hangs, and --rm then removes it.
  docker run --name "$SIGNALS" "${limits[@]}" --cpus 1 --memory 512m --read-only \
    --volume "$TOOLS/rtl_tcp.py:/rtl_tcp.py:ro" --volume "$STATE/samples:/samples:ro" \
    --tmpfs /etc/openwebrx --tmpfs /var/lib/openwebrx \
    --entrypoint timeout "$IMAGE" --kill-after=10 "$seconds" python3 -u /rtl_tcp.py /samples 1234 1235 > /dev/null
  docker run --name "$NAME" "${limits[@]}" --cpus 4 --memory 1500m --publish "127.0.0.1:$port:8073" \
    --volume "$TOOLS/serve.sh:/serve.sh:ro" --volume "$STATE/settings:/settings:ro" \
    --tmpfs /etc/openwebrx --tmpfs /var/lib/openwebrx --tmpfs /tmp \
    --entrypoint timeout "$IMAGE" --kill-after=10 "$seconds" sh /serve.sh > /dev/null
  for _ in $(seq 1 120); do
    if curl -sf "http://127.0.0.1:$port/status.json" > /dev/null; then
      trap - EXIT INT TERM
      echo "OpenWebRX+ on http://127.0.0.1:$port/"
      printf 'it stops by itself at %(%Y-%m-%d %H:%M)T\n' "$((EPOCHSECONDS + seconds))"
      return 0
    fi
    [[ -n "$(docker ps --quiet --filter "name=^$NAME\$")" ]] || break
    sleep 0.5
  done
  docker logs "$NAME" 2>&1 | tail -20 >&2 || true
  refuse "it didn't start"
}

# Four seconds of a made-up M17 call from N0APP, made by the M17 tool in the image.
m17_call() {
  python3 -c '
import math, struct, sys
for i in range(8000 * 33 // 10):
    sys.stdout.buffer.write(struct.pack("<h", round(8000 * math.sin(2 * math.pi * 500 * i / 8000))))' |
    docker run --rm --interactive --name "$NAME-m17" --network none --entrypoint m17-mod "$IMAGE" -S N0APP -q 2> /dev/null
}

[[ $# -ge 1 ]] || usage
command="$1"
shift
command -v docker > /dev/null || refuse "needs docker"
case "$command" in
  start) start "$@" ;;
  stop) stop; echo "stopped" ;;
  logs) docker logs "$NAME" ;;
  ask) python3 "$TOOLS/ask.py" "$@" ;;
  capture) python3 "$TOOLS/capture.py" "$@" ;;
  *) usage ;;
esac
