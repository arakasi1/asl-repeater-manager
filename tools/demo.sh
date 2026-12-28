#!/usr/bin/env bash
# Start, log into and stop demo instances for browser checks, one per port.
# Each demo runs this checkout's code (worktrees included) on a scratch copy of
# config/ with its own empty data dir, so parallel agents never share state and
# never touch the repo. Stops go by saved PID only: a pattern kill would take
# down other agents' demos too.
#
#   tools/demo.sh start <stock|hub> <port> [--set SECTION.KEY=VALUE]... [--public none|read|limited] [--data DIR] [--for HOURS]
#   tools/demo.sh login <port> <viewer|operator|admin>   # prints the session cookie
#   tools/demo.sh stop <port>
#   tools/demo.sh list
#
# --set writes a setting into the demo's copy of asl-rm.ini, adding the key or section if it isn't there
# (--set site.network_map=no). --public X is --set server.public=X.
#
# A demo stops by itself after 4 hours, or after --for HOURS (fractions too; 0: never).
# State lives in $ASL_RM_DEMO_STATE (default ${TMPDIR:-/tmp}/asl-rm-demos)/<port>/.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
STATE="${ASL_RM_DEMO_STATE:-${TMPDIR:-/tmp}/asl-rm-demos}"
PASSWORD="demo-password"

usage() {
  sed -n '8,17p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
  exit 2
}

# A demo that stopped by itself leaves its demo.pid behind, and that number can be another process's by now,
# so the PID counts only while its command line is a dashboard on this port.
running() {
  local pid_file="$1/demo.pid" args
  [[ -f "$pid_file" ]] || return 1
  args="$(tr '\0' ' ' 2>/dev/null < "/proc/$(cat "$pid_file")/cmdline")"
  [[ "$args" == *"asl_rm "*"--port $(basename "$1") "* ]]
}

# Whether the process itself listens on the port: another program can answer there, and the demo then ends.
listens() {
  local sockets
  sockets="$(awk -v port="$2" 'BEGIN { port = sprintf(":%04X$", port) }
    $4 == "0A" && $2 ~ port { print "socket:[" $10 "]" }' /proc/net/tcp)"
  [[ -n "$sockets" ]] && grep -qxF "$sockets" < <(readlink "/proc/$1/fd/"* 2>/dev/null)
}

# A section holds no dot or ], a key no = or : (configparser splits at either) and can't begin like a comment or header.
SETTING='^[^].=]*[^].=[:space:]][^].=]*\.[[:space:]]*[^=:#;[:space:][][^=:]*='

# Adds a SECTION.KEY=VALUE to the caller's settings array, or exits with the usage.
add_setting() {
  [[ "$1" != *[$'\n\r']* && "$1" =~ $SETTING ]] || usage
  settings+=("$1")
}

# Writes SECTION.KEY=VALUE settings into an ini the way the dashboard's configparser reads it, keeping its comments.
write_settings() {
  python3 -I - "$@" <<'EOF'
import re
import sys


def put(lines: list[str], section: str, key: str, value: str) -> list[str]:
    """The ini's lines with one key of one section set."""
    kept: list[str] = []
    here = indent = end = None  # the section and option indent we are in; where the section's last value ends
    found = replacing = False
    for line in lines:
        text = line.strip()
        if text and not text.startswith(("#", ";")):
            depth = len(line) - len(line.lstrip())
            if indent is not None and depth > indent:  # more of the value above
                if replacing:
                    continue
            elif header := re.match(r"\[(.+)\]", text):
                here, indent, replacing = header[1], None, False
            else:
                indent = depth
                replacing = here == section and re.split("[=:]", text)[0].rstrip().lower() == key.lower()
                if replacing:
                    line, found = f"{line[:depth]}{key} = {value}".rstrip(), True
            if here == section:
                end = len(kept) + 1
        kept.append(line)
    if not found:
        added = f"{key} = {value}".rstrip()
        if end is None:
            kept += [f"[{section}]", added, ""]
        else:
            kept.insert(end, added)
    return kept


path = sys.argv[1]
with open(path, encoding="utf-8") as ini:
    lines = ini.read().split("\n")
for setting in sys.argv[2:]:
    section, rest = setting.split(".", 1)
    key, value = rest.split("=", 1)
    lines = put(lines, section.strip(), key.strip(), value.strip())
with open(path, "w", encoding="utf-8") as ini:
    ini.write("\n".join(lines))
EOF
}

start() {
  [[ $# -ge 2 ]] || usage
  local kind="$1" port="$2" data="" hours="4" settings=()
  shift 2
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --set) [[ $# -ge 2 ]] || usage; add_setting "$2"; shift 2 ;;
      --public) [[ $# -ge 2 ]] || usage; add_setting "server.public=$2"; shift 2 ;;
      --data) data="$2"; shift 2 ;;
      --for) [[ $# -ge 2 ]] || usage; hours="$2"; shift 2 ;;
      *) usage ;;
    esac
  done
  local seconds=""
  if [[ "$hours" =~ ^([0-9]+\.?[0-9]*|\.[0-9]+)$ ]]; then
    # Under a second can round to no timer at all, and a huge number is a mistake for 0.
    seconds="$(LC_ALL=C awk -v hours="$hours" 'BEGIN {
      seconds = hours * 3600
      if (seconds == 0 || (seconds >= 1 && hours <= 8760)) printf "%.3f", seconds
    }')"
  fi
  if [[ -z "$seconds" ]]; then
    echo "--for takes a number of hours: from 0.0003 (a second) to 8760 (a year), or 0 for never; got '$hours'" >&2
    exit 2
  fi
  local dir="$STATE/$port" ini data_dir
  case "$kind" in
    stock) ini="$dir/config/asl-rm.ini"; data_dir="$dir/data" ;;
    hub) ini="$dir/config/hub-demo/asl-rm.ini"; data_dir="$dir/data/hub-demo" ;;
    *) usage ;;
  esac
  if running "$dir"; then
    echo "port $port already has a demo (pid $(cat "$dir/demo.pid")); stop it first" >&2
    exit 1
  fi
  rm -rf "$dir"
  mkdir -p "$dir" "$data_dir"
  cp -r "$REPO/config" "$dir/config"
  # Seed from existing data (for example the main checkout's data/hub-demo, which has history).
  [[ -n "$data" ]] && cp -r "$data/." "$data_dir/"
  if [[ ${#settings[@]} -gt 0 ]]; then
    write_settings "$ini" "${settings[@]}"
  fi
  echo "$kind" > "$dir/kind"
  # The & covers only python, so the saved PID is the server's own. The timer outlives the exec and ends the
  # server by SIGALRM: no watchdog for stop to clean up, or to kill whatever has this PID hours later.
  local launch='import os, signal, sys
signal.setitimer(signal.ITIMER_REAL, float(sys.argv[1]))
os.execvp("python3", ["python3", "-m", "asl_rm", *sys.argv[2:]])'
  local started="$EPOCHSECONDS"
  (cd "$REPO"; nohup python3 -c "$launch" "$seconds" --config "$ini" --port "$port" --listen 127.0.0.1 \
    > "$dir/demo.log" 2>&1 & echo $! > "$dir/demo.pid")
  for _ in $(seq 1 100); do
    if listens "$(cat "$dir/demo.pid")" "$port" && curl -sf "http://127.0.0.1:$port/api/health" > /dev/null; then
      echo "$kind demo on http://127.0.0.1:$port/ (pid $(cat "$dir/demo.pid"), dir $dir)"
      if [[ "${seconds%.*}" -gt 0 ]]; then
        printf 'it stops by itself at %(%Y-%m-%d %H:%M:%S)T\n' "$((started + ${seconds%.*}))"
      else
        echo "it never stops by itself; stop it with: tools/demo.sh stop $port"
      fi
      return 0
    fi
    # Not running(): for a moment the new PID is still this script's own copy, on its way to Python.
    if ! kill -0 "$(cat "$dir/demo.pid")" 2>/dev/null; then
      if [[ "${seconds%.*}" -gt 0 && $((EPOCHSECONDS - started)) -ge "${seconds%.*}" ]]; then
        echo "the demo reached its --for limit before it answered; give it longer" >&2
        exit 1
      fi
      echo "demo exited; last log lines:" >&2
      tail -20 "$dir/demo.log" >&2
      exit 1
    fi
    sleep 0.2
  done
  echo "demo didn't answer /api/health within 20 s; log: $dir/demo.log" >&2
  exit 1
}

login() {
  [[ $# -eq 2 ]] || usage
  local port="$1" role="$2" dir="$STATE/$1"
  running "$dir" || { echo "no running demo on port $port" >&2; exit 1; }
  local data_dir="$dir/data"
  [[ "$(cat "$dir/kind")" == "hub" ]] && data_dir="$dir/data/hub-demo"
  # Write the user straight into the store: /api/setup only works on an empty one.
  (cd "$REPO" && python3 - "$data_dir/asl-rm.db" "demo-$role" "$PASSWORD" "$role" <<'EOF'
import sys
from pathlib import Path
from asl_rm.auth import AuthStore
db, name, password, role = sys.argv[1:]
store = AuthStore(Path(db))
try:
    store.create_user(name, password, role)
except ValueError as exc:
    if "already exists" not in str(exc):
        raise
EOF
  )
  local jar="$dir/cookies-$role.txt"
  curl -sf -c "$jar" -H 'content-type: application/json' \
    -d "{\"username\": \"demo-$role\", \"password\": \"$PASSWORD\"}" \
    "http://127.0.0.1:$port/api/login" > /dev/null
  local cookie
  cookie="$(awk '$6 == "asl-rm" { print $7 }' "$jar")"
  [[ -n "$cookie" ]] || { echo "login failed for demo-$role" >&2; exit 1; }
  echo "asl-rm=$cookie"
}

stop() {
  [[ $# -eq 1 ]] || usage
  local dir="$STATE/$1"
  if running "$dir"; then
    kill "$(cat "$dir/demo.pid")"
    echo "stopped demo on port $1"
  else
    echo "no running demo on port $1"
  fi
  rm -f "$dir/demo.pid"
}

list() {
  local dir
  for dir in "$STATE"/*/; do
    [[ -d "$dir" ]] || continue
    dir="${dir%/}"
    running "$dir" && echo "$(basename "$dir") $(cat "$dir/kind") pid $(cat "$dir/demo.pid") $dir"
  done
  return 0
}

[[ $# -ge 1 ]] || usage
command="$1"
shift
case "$command" in
  start) start "$@" ;;
  login) login "$@" ;;
  stop) stop "$@" ;;
  list) list ;;
  *) usage ;;
esac
