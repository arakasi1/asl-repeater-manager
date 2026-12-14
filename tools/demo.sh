#!/usr/bin/env bash
# Start, log into and stop demo instances for browser checks, one per port.
# Each demo runs this checkout's code (worktrees included) on a scratch copy of
# config/ with its own empty data dir, so parallel agents never share state and
# never touch the repo. Stops go by saved PID only: a pattern kill would take
# down other agents' demos too.
#
#   tools/demo.sh start <stock|hub> <port> [--public none|read|limited] [--data DIR]
#   tools/demo.sh login <port> <viewer|operator|admin>   # prints the session cookie
#   tools/demo.sh stop <port>
#   tools/demo.sh list
#
# State lives in $SMELITE_DEMO_STATE (default ${TMPDIR:-/tmp}/smelite-demos)/<port>/.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
STATE="${SMELITE_DEMO_STATE:-${TMPDIR:-/tmp}/smelite-demos}"
PASSWORD="demo-password"

usage() {
  sed -n '8,13p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
  exit 2
}

running() {
  local pid_file="$1/demo.pid"
  [[ -f "$pid_file" ]] && kill -0 "$(cat "$pid_file")" 2>/dev/null
}

start() {
  [[ $# -ge 2 ]] || usage
  local kind="$1" port="$2" public="" data=""
  shift 2
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --public) public="$2"; shift 2 ;;
      --data) data="$2"; shift 2 ;;
      *) usage ;;
    esac
  done
  local dir="$STATE/$port" ini data_dir
  case "$kind" in
    stock) ini="$dir/config/smelite.ini"; data_dir="$dir/data" ;;
    hub) ini="$dir/config/hub-demo/smelite.ini"; data_dir="$dir/data/hub-demo" ;;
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
  if [[ -n "$public" ]]; then
    sed -i "s/^public = .*/public = $public/" "$ini"
  fi
  echo "$kind" > "$dir/kind"
  # The & covers only python, so the saved PID is the server's own.
  (cd "$REPO"; nohup python3 -m smelite --config "$ini" --port "$port" --listen 127.0.0.1 \
    > "$dir/demo.log" 2>&1 & echo $! > "$dir/demo.pid")
  for _ in $(seq 1 100); do
    if curl -sf "http://127.0.0.1:$port/api/health" > /dev/null; then
      echo "$kind demo on http://127.0.0.1:$port/ (pid $(cat "$dir/demo.pid"), dir $dir)"
      return 0
    fi
    if ! running "$dir"; then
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
  [[ -f "$dir/kind" ]] || { echo "no demo started on port $port" >&2; exit 1; }
  local data_dir="$dir/data"
  [[ "$(cat "$dir/kind")" == "hub" ]] && data_dir="$dir/data/hub-demo"
  # Write the user straight into the store: /api/setup only works on an empty one.
  (cd "$REPO" && python3 - "$data_dir/smelite.db" "demo-$role" "$PASSWORD" "$role" <<'EOF'
import sys
from pathlib import Path
from smelite.auth import AuthStore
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
  cookie="$(awk '$6 == "smelite" { print $7 }' "$jar")"
  [[ -n "$cookie" ]] || { echo "login failed for demo-$role" >&2; exit 1; }
  echo "smelite=$cookie"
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
