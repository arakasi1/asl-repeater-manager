#!/usr/bin/env bash
# The full suite, the gate's tests included, one process per test file, run in parallel.
# The tests mostly wait on sockets and demo timers, so a serial run leaves the
# CPU idle. Prints only the failing files' output and a total.
# TEST_JOBS sets how many files run at once (default: the CPU count).
set -euo pipefail
cd "$(dirname "$0")/.."

jobs="${TEST_JOBS:-$(nproc)}"
logs="$(mktemp -d)"
trap 'rm -rf "$logs"' EXIT
export PYTHONDONTWRITEBYTECODE=1
files=(tests/test_*.py gate/tests/test_*.py)

# Largest files first, so a slow file doesn't start last and set the finish time.
mkdir -p "$logs/tests" "$logs/gate/tests"
ls -S "${files[@]}" | xargs -P "$jobs" -I{} \
  sh -c 'python3 tests/run_file.py "$1" >"$2/$1.log" 2>&1 || touch "$2/$1.failed"' _ {} "$logs"

ran="$(cat "$logs"/{,gate/}tests/*.log | sed -n 's/^Ran \([0-9]*\) tests\{0,1\} in .*/\1/p' | awk '{s += $1} END {print s + 0}')"
skipped="$(cat "$logs"/{,gate/}tests/*.log | sed -n 's/.*skipped=\([0-9]*\).*/\1/p' | awk '{s += $1} END {print s + 0}')"

shopt -s nullglob
failed=("$logs"/{,gate/}tests/*.failed)
if (( ${#failed[@]} )); then
  for marker in "${failed[@]}"; do
    file="${marker#"$logs"/}"
    file="${file%.failed}"
    echo "===== $file"
    tail -n 120 "$logs/$file.log"
  done
  echo "FAILED: ${#failed[@]} file(s) of ${#files[@]}, $ran tests ran"
  exit 1
fi
echo "OK: $ran tests in ${#files[@]} files (skipped=$skipped)"
