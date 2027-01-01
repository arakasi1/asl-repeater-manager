#!/usr/bin/env bash
# Shows what a change did to the page: runs a demo of BASE_REF and one of the working tree, loads both in Chromium with
# the same live data, and compares every element's tag, attributes, text, size and computed style.
#
#   tools/page-diff.sh BASE_REF <stock|hub> [--set SECTION.KEY=VALUE]... [--widths 360,768,1280] [--role viewer|operator|admin]
#
# --set changes a setting in both demos, as in tools/demo.sh (--set site.network_map=no). Without --role nobody is
# logged in.
#
# The hub demo's made-up Web SDR is left out, since its live picture isn't in the recording that both pages get. Put it
# in with --set web_sdr.url=demo.
#
# Exits 0 if the page is the same at every width, 1 if it differs at any, and 2 for wrong usage or a demo or browser it
# can't use. docs/development.md says what it can't see. Needs git, curl, node and playwright-cli.
set -euo pipefail

TOOLS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(dirname "$TOOLS")"
PARTS="$TOOLS/page-diff"

usage() {
  sed -n '5,8p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2
  exit 2
}

refuse() {
  echo "page-diff: $1" >&2
  exit 2
}

[[ $# -ge 2 && ( "$2" == "stock" || "$2" == "hub" ) ]] || usage
base="$1" kind="$2"
shift 2
widths="360,768,1280" role="" settings=(--set web_sdr.url=)
while [[ $# -gt 0 ]]; do
  [[ $# -ge 2 ]] || usage
  case "$1" in
    --set) settings+=(--set "$2") ;;
    --widths) widths="$2" ;;
    --role) role="$2" ;;
    *) usage ;;
  esac
  shift 2
done
[[ "$widths" =~ ^[1-9][0-9]{2,3}(,[1-9][0-9]{2,3})*$ && "$role" =~ ^(|viewer|operator|admin)$ ]] || usage

for need in git curl node playwright-cli; do
  command -v "$need" > /dev/null || refuse "needs $need"
done
commit="$(git -C "$REPO" rev-parse --verify --quiet --end-of-options "$base^{commit}")" || refuse "no commit \"$base\""

# What the working tree changes in either, untracked files too. Read before a demo runs, which can write caches there.
unseen="$(cd "$REPO" && { git diff --name-only "$commit" -- asl_rm config && git ls-files --others --exclude-standard -- asl_rm config; } \
  | cut -d/ -f1 | sort -u)"

work="$(mktemp -d "${TMPDIR:-/tmp}/page-diff.XXXXXX")"
export ASL_RM_DEMO_STATE="$work/demos"
session="page-diff-$$"
ports=() starting=()
browser() {
  # In a session of its own: Ctrl-C goes to everything in the terminal's, and would cut off its open or its close halfway.
  (cd "$work/browser" && exec setsid --wait playwright-cli "-s=$session" "$@")
}
finish() {
  trap '' INT TERM HUP
  # Neither a demo nor the browser can be stopped while it is still starting.
  [[ ${#starting[@]} -eq 0 ]] || wait "${starting[@]}" || true
  browser close > /dev/null 2>&1 || true
  local port pid
  for port in "${ports[@]}"; do
    pid="$(cat "$ASL_RM_DEMO_STATE/$port/demo.pid" 2>/dev/null)" || continue
    "$TOOLS/demo.sh" stop "$port" > /dev/null
    while kill -0 "$pid" 2>/dev/null; do sleep 0.05; done  # until then it still writes to the folder
  done
  rm -rf "$work"
}
trap finish EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP

mkdir "$work/base" "$work/browser"
git -C "$REPO" archive "$commit" | tar -x -C "$work/base"
# The base's own demo.sh may be older than --set. A demo runs the code and config beside its demo.sh.
mkdir -p "$work/base/tools"
cp "$TOOLS/demo.sh" "$work/base/tools/demo.sh"
scripts=("$work/base/tools/demo.sh" "$TOOLS/demo.sh")
names=("$base" "the working tree")

# Both are open at once, so they differ.
read -ra ports < <(python3 -c 'import socket
held = [socket.create_server(("127.0.0.1", 0)) for _ in range(2)]
print(*(sock.getsockname()[1] for sock in held))')
# In the background, here and below, so a signal is acted on at once. The limit is for a run that was killed outright.
for side in 0 1; do
  "${scripts[side]}" start "$kind" "${ports[side]}" --for 1 "${settings[@]}" > "$work/start-$side.txt" 2>&1 &
  starting+=($!)
done
for side in 0 1; do
  wait "${starting[side]}" || refuse "the demo of ${names[side]} didn't start:
$(cat "$work/start-$side.txt")"
done
cookies=()
for side in 0 1; do
  # Also for a logged-out page: a demo with no user opens its setup dialog.
  cookie="$("${scripts[side]}" login "${ports[side]}" "${role:-admin}" 2> "$work/login.txt")" \
    || refuse "can't log in to the demo of ${names[side]}: $(tail -n 3 "$work/login.txt")"
  cookies+=("${role:+${cookie#asl-rm=}}")
done

browser open about:blank > "$work/open.txt" 2>&1 &
starting+=($!)
wait $! || refuse "playwright-cli can't open a browser:
$(grep -E '^Error:|^\[[A-Za-z0-9]*Error|FATAL' "$work/open.txt" || head -c 2000 "$work/open.txt")"
worst=0
IFS=, read -ra sizes <<< "$widths"
for width in "${sizes[@]}"; do
  {
    echo "async (page) => {"
    cat "$PARTS"/{read,compare,run}.js
    node -e 'const [width, basePort, workPort, baseCookie, workCookie] = process.argv.slice(1);
      const options = { width: Number(width), base: { port: basePort, cookie: baseCookie }, work: { port: workPort, cookie: workCookie } };
      console.log(`return JSON.stringify(await diffPage(page, ${JSON.stringify(options)}));`)' \
      "$width" "${ports[@]}" "${cookies[@]}"
    echo "}"
  } > "$work/browser/check.js"
  browser --raw run-code --filename="$work/browser/check.js" > "$work/result.txt" 2>&1 &
  wait $! || true
  code=0
  node -e 'const text = require("fs").readFileSync(process.argv[1], "utf8");
    let result;
    // Among other lines at times: playwright-cli also says here that there is a newer one.
    try { result = JSON.parse(JSON.parse(text.split("\n").find((line) => line.startsWith("\"{")))); } catch { result = { problem: `the browser gave up:\n${text.slice(0, 2000)}` }; }
    if (result.problem) { console.error(`page-diff: ${result.problem}`); process.exit(2); }
    console.log(result.lines.join("\n"));
    process.exit(result.same ? 0 : 1)' "$work/result.txt" || code=$?
  [[ "$code" -le 1 ]] || exit 2
  [[ "$code" -eq 0 ]] || worst=1
done
if [[ -n "$unseen" ]]; then
  echo "Also changed: ${unseen//$'\n'/\/ and }/. A change in what the server sends isn't seen, startup data aside: both pages got the working tree's."
fi
exit "$worst"
