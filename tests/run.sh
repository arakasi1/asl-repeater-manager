#!/usr/bin/env bash
# Fork tooling: the full suite, one process per test file, run in parallel.
# The tests mostly wait on sockets and demo timers, so a serial run leaves the
# CPU idle. Prints only the failing files' output and a total.
# TEST_JOBS sets how many files run at once (default: the CPU count).
set -euo pipefail
cd "$(dirname "$0")/.."

jobs="${TEST_JOBS:-$(nproc)}"
logs="$(mktemp -d)"
trap 'rm -rf "$logs"' EXIT
export PYTHONDONTWRITEBYTECODE=1

# Largest files first, so a slow file doesn't start last and set the finish time.
ls -S tests/test_*.py | xargs -n1 basename | xargs -P "$jobs" -I{} \
  sh -c 'python3 tests/run_file.py "$1" >"$2/$1.log" 2>&1 || touch "$2/$1.failed"' _ {} "$logs"

ran="$(cat "$logs"/*.log | sed -n 's/^Ran \([0-9]*\) tests\{0,1\} in .*/\1/p' | awk '{s += $1} END {print s + 0}')"
skipped="$(cat "$logs"/*.log | sed -n 's/.*skipped=\([0-9]*\).*/\1/p' | awk '{s += $1} END {print s + 0}')"

shopt -s nullglob
failed=("$logs"/*.failed)
if (( ${#failed[@]} )); then
  for marker in "${failed[@]}"; do
    file="$(basename "$marker" .failed)"
    echo "===== $file"
    tail -n 120 "$logs/$file.log"
  done
  echo "FAILED: ${#failed[@]} file(s) of $(ls tests/test_*.py | wc -l), $ran tests ran"
  exit 1
fi
echo "OK: $ran tests in $(ls tests/test_*.py | wc -l) files (skipped=$skipped)"
